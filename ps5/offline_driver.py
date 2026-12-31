"""Build and verify a Linux ICD using Oberon's pinned PS5 RADV host model.

Adapted from SpaceAnimalsRecomp/ps5/offline_driver.py. No reference game
shader/cache bytes or console archive replacements are used.

This never builds, stages or replaces the console archive. The host ICD uses
the console dependency's source, patches, generated-kernel tools and build ID.
The unchanged upstream host allocation/submission model never runs PC GPU work.
The original archive's generated NIR is exported locally into generated wrapper
sources so different historical CLC tools cannot silently change compiler helpers.
"""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "ps5/driver/manifest.json"
# Compared byte-for-byte with the selected console archive's observed build.
# These are compiler-generated helpers, not owner/game data.
CLC_FILES = (
    "src/poly/cl/libpoly.spv", "src/poly/cl/libpoly.cpp", "src/poly/cl/libpoly.h",
    "src/amd/vulkan/libradv_cl.spv", "src/amd/vulkan/libradv_cl.cpp", "src/amd/vulkan/libradv_cl.h",
)

HOST_OVERLAY_SHA256 = "none"


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_pin(manifest=MANIFEST):
    manifest = Path(manifest)
    pin = json.loads(manifest.read_text())
    patch_set = hashlib.sha256()
    for section in ("patches", "recipe"):
        for item in pin[section]:
            path = manifest.parent / item["path"]
            if not path.is_file() or sha256(path) != item["sha256"]:
                raise ValueError(f"frozen recipe pin mismatch: {path}")
            if section == "patches":
                patch_set.update(path.name.encode() + b"\0" + path.read_bytes())
    if patch_set.hexdigest() != pin["patch_set_sha256"]:
        raise ValueError("frozen patch set pin mismatch")
    return pin


def verify_tool(path, expected):
    path = Path(path).resolve()
    if not path.is_file() or sha256(path) != expected:
        raise ValueError(f"host tool pin mismatch: {path}")
    return {"path": str(path), "sha256": expected}


def verify_console_archive(path, pin):
    path = Path(path)
    if (not path.is_file() or path.stat().st_size != pin["artifact"]["size"]
            or sha256(path) != pin["artifact"]["sha256"]):
        raise ValueError(f"console archive pin mismatch: {path}")
    return {"path": str(path.resolve()), "sha256": pin["artifact"]["sha256"],
            "size": path.stat().st_size}


def source_digest(source, files):
    digest = hashlib.sha256()
    for name in files:
        path = source / name
        if not path.is_file():
            raise ValueError(f"host compiler source changed: {path}")
        digest.update(name.encode() + b"\0" + bytes.fromhex(sha256(path)))
    return digest.hexdigest()


def export_source(checkout, workdir, pin, recipe_dir=MANIFEST.parent):
    """Use git objects, never the sibling working tree; verify resumed exports."""
    checkout, workdir, recipe_dir = Path(checkout), Path(workdir), Path(recipe_dir)
    revision = pin["mesa"]["revision"]
    exists = subprocess.run(["git", "-C", str(checkout), "cat-file", "-e", revision + "^{commit}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if exists.returncode:
        raise ValueError(f"Mesa checkout {checkout} does not contain pinned revision {revision}")
    source, record = workdir / "source", workdir / "source.json"
    identity = {"revision": revision, "patch_set_sha256": pin["patch_set_sha256"]}
    if record.is_file():
        saved = json.loads(record.read_text())
        if any(saved.get(key) != value for key, value in identity.items()):
            raise ValueError("host compiler source identity changed; use a new isolated work directory")
        if source_digest(source, saved["files"]) != saved["sha256"]:
            raise ValueError("host compiler source contents changed")
        return saved
    if source.exists():
        raise ValueError("host compiler source exists without provenance; use a new isolated work directory")
    workdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="export-", dir=workdir) as temporary:
        temporary = Path(temporary)
        archive = temporary / "source.tar"
        with archive.open("wb") as stream:
            subprocess.run(["git", "-C", str(checkout), "archive", revision], stdout=stream, check=True)
        staging = temporary / "source"
        staging.mkdir()
        subprocess.run(["tar", "-xf", str(archive), "-C", str(staging)], check=True)
        for patch in pin["patches"]:
            subprocess.run(["patch", "--batch", "--forward", "-p1", "-i", str((recipe_dir / patch["path"]).resolve())],
                           cwd=staging, check=True, stdout=subprocess.DEVNULL)
        files = sorted(str(path.relative_to(staging)) for path in staging.rglob("*") if path.is_file())
        saved = dict(identity, files=files, sha256=source_digest(staging, files),
                     git_tree=subprocess.check_output(["git", "-C", str(checkout), "rev-parse", revision + "^{tree}"],
                                                      text=True).strip())
        staging.rename(source)
        record.write_text(json.dumps(saved, indent=2) + "\n")
    return saved


def host_options(pin):
    return list(pin["meson_options"]) + ["-Ddefault_library=shared", "-Dradv-build-id=" + pin["radv_build_id"]]


def record_build_recipe(build, recipe_file, recipe):
    if (build / "build.ninja").is_file():
        if not recipe_file.is_file() or json.loads(recipe_file.read_text()) != recipe:
            raise ValueError("host build recipe missing or changed; use a new isolated work directory")
    recipe_file.write_text(json.dumps(recipe, indent=2) + "\n")


def validate_build_configuration(build, pin):
    effective = {item["name"]: item["value"] for item in
                 json.loads((build / "meson-info/intro-buildoptions.json").read_text())}
    for argument in host_options(pin):
        if argument.startswith("-D"):
            name, expected = argument[2:].split("=", 1)
        else:
            name, expected = argument[2:].replace("-", "_").split("=", 1)
        actual = effective.get(name)
        text = ",".join(str(item) for item in actual) if isinstance(actual, list) else str(actual).lower()
        if text != expected.lower():
            raise ValueError(f"effective Meson {name} differs from pinned recipe: {actual}")
    for name in ("c_args", "cpp_args", "c_link_args", "cpp_link_args"):
        if effective.get(name) != []:
            raise ValueError(f"unexpected effective Meson compiler override: {name}")
    return effective


def find_executable(name):
    override = os.environ.get(name.upper())
    found = override or shutil.which(name)
    if not found:
        candidates = [ROOT.parent / "eow-ps5-venv/bin" / name,
                      ROOT.parent / "ps5stack/host/python-tools/bin" / name]
        found = next((str(path) for path in candidates if path.is_file()), None)
    if not found or not os.access(found, os.X_OK):
        raise ValueError(f"required host build tool unavailable: {name}")
    # Keep clang++'s invoked name: it is a symlink to clang, but selects the
    # C++ driver and standard-library link behavior by argv[0].
    return str(Path(found).absolute())


def build_jobs():
    """Compile jobs for the host driver: at most ten, one for each 1.5 GB of memory, never fewer than the earlier three."""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return "-j" + str(max(3, min(10, (os.cpu_count() or 4) - 2, memory // (3 << 29))))


def clc_tools(workdir, pin):
    records = {}
    for name, expected in pin["toolchain"]["host_clc"].items():
        relative = "src/compiler/clc/mesa_clc" if name == "mesa_clc" else "src/compiler/spirv/vtn_bindgen2"
        candidates = [workdir / "tools" / name, ROOT.parent / "SpaceAnimalsRecomp/work/ps5-offline-driver/tools" / name]
        if os.environ.get("PS5_HOST_CLC_BIN"):
            candidates.append(Path(os.environ["PS5_HOST_CLC_BIN"]) / name)
        candidates.extend(ROOT.parent / base / ".deps/work/radv-clc-build" / relative
                          for base in ("PS5_Vulkan", "ps5stack/PS5_Vulkan"))
        valid = next((path for path in candidates if path.is_file() and sha256(path) == expected), None)
        if valid is None:
            raise ValueError(f"pinned {name} executable unavailable; set PS5_HOST_CLC_BIN")
        destination = workdir / "tools" / name
        destination.parent.mkdir(exist_ok=True)
        if valid.resolve() != destination.resolve():
            shutil.copy2(valid, destination)
        records[name] = verify_tool(destination, expected)
    return records


def stage_zlib(source, pin):
    """Reuse verified wrap archives locally; Meson is forbidden to download."""
    cache = source / "subprojects/packagecache"
    cache.mkdir(exist_ok=True)
    for name, expected in (("zlib-1.3.1.tar.gz", pin["zlib"]["source_sha256"]),
                           ("zlib_1.3.1-1_patch.zip", pin["zlib"]["wrap_patch_sha256"])):
        candidates = [cache / name, ROOT.parent / "SpaceAnimalsRecomp/work/ps5-offline-driver/source/subprojects/packagecache" / name]
        candidates.extend(ROOT.parent / base / ".deps/work/radv-src/subprojects/packagecache" / name
                          for base in ("ps5stack/PS5_Vulkan", "PS5_Vulkan"))
        valid = next((path for path in candidates if path.is_file() and sha256(path) == expected), None)
        if valid is None:
            raise ValueError(f"verified local Mesa wrap archive unavailable: {name}")
        if valid.resolve() != (cache / name).resolve():
            shutil.copy2(valid, cache / name)


def clean_environment(environment=None):
    compiler = {"CC", "CXX", "CPP", "LD", "AR", "AS", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS",
                "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "COMPILER_PATH",
                "GCC_EXEC_PREFIX", "PYTHONPATH", "PYTHONHOME", "CC_LD", "CXX_LD"}
    return {key: value for key, value in (os.environ if environment is None else environment).items()
            if not key.startswith(("VK_", "RADV_", "ACO_", "MESA_", "RECOMP_", "AMD_", "LD_", "PKG_CONFIG_"))
            and key not in compiler}


def host_dependencies(workdir):
    """Extract a pinned Ubuntu development package locally, never install it."""
    package_name = "libdrm-dev_2.4.131-1_amd64.deb"
    expected = "cfec0a51730336538df6c2bbb4f5b473bdcac9281def27981edbdccec99a9be9"
    package = workdir / package_name
    known = ROOT.parent / "SpaceAnimalsRecomp/work/ps5-offline-driver" / package_name
    if not package.exists() and known.exists():
        shutil.copy2(known, package)
    if not package.exists():
        subprocess.run(["apt-get", "download", "libdrm-dev=2.4.131-1"], cwd=workdir, check=True,
                       stdout=sys.stderr, stderr=sys.stderr)
    if sha256(package) != expected:
        raise ValueError("isolated libdrm development package pin mismatch")
    prefix = workdir / "host-deps"
    marker = prefix / "verified.json"
    if marker.is_file():
        saved = json.loads(marker.read_text())
        if source_digest(prefix, saved["files"]) != saved["files_sha256"]:
            raise ValueError("isolated libdrm development files changed")
        return saved
    subprocess.run(["dpkg-deb", "-x", str(package), str(prefix)], check=True)
    pcdir = prefix / "usr/lib/x86_64-linux-gnu/pkgconfig"
    for pc in pcdir.glob("*.pc"):
        pc.write_text(pc.read_text().replace("prefix=/usr\n", f"prefix={prefix}/usr\n"))
    # The dev package's linker symlink expects the runtime, already installed
    # on this host. Record its bytes too; do not install or overwrite it.
    runtime = Path("/usr/lib/x86_64-linux-gnu/libdrm.so.2").resolve()
    if not runtime.is_file():
        raise ValueError("installed libdrm runtime is unavailable")
    (prefix / "usr/lib/x86_64-linux-gnu/libdrm.so.2").symlink_to(runtime)
    files = sorted(str(path.relative_to(prefix)) for path in prefix.rglob("*") if path.is_file())
    saved = {"package": "libdrm-dev", "version": "2.4.131-1", "sha256": expected,
             "source": "http://archive.ubuntu.com/ubuntu/pool/main/libd/libdrm/" + package_name,
             "package_path": str(package), "prefix": str(prefix), "pkg_config_path": str(pcdir),
             "runtime": {"path": str(runtime), "sha256": sha256(runtime)},
             "files": files, "files_sha256": source_digest(prefix, files)}
    marker.write_text(json.dumps(saved, indent=2) + "\n")
    return saved


def clc_runtime(workdir, tools):
    """Keep the already observed CLC executables' nonstandard libraries local."""
    runtime = workdir / "clc-runtime"
    runtime.mkdir(exist_ok=True)
    candidates = {
        "libLLVMSPIRVLib.so.21.1": ROOT.parent / "SpaceAnimalsRecomp/work/ps5-offline-driver/clc-runtime/libLLVMSPIRVLib.so.21.1",
        "libclang-cpp.so.21.1": ROOT.parent / "SpaceAnimalsRecomp/work/ps5-offline-driver/clc-runtime/libclang-cpp.so.21.1",
    }
    for name, origin in candidates.items():
        if os.environ.get("PS5_HOST_CLC_RUNTIME"):
            origin = Path(os.environ["PS5_HOST_CLC_RUNTIME"]) / name
        destination = runtime / name
        if not destination.is_file():
            if not origin.is_file():
                raise ValueError(f"existing pinned CLC runtime library unavailable: {origin}")
            shutil.copy2(origin, destination)
    env = clean_environment()
    env["LD_LIBRARY_PATH"] = str(runtime)
    dependencies = {}
    for tool in tools.values():
        linked = subprocess.check_output(["ldd", tool["path"]], env=env, text=True)
        if "not found" in linked:
            raise ValueError(f"pinned CLC runtime has unresolved libraries: {linked}")
        for line in linked.splitlines():
            parts = line.strip().split()
            if len(parts) >= 3 and parts[1] == "=>" and Path(parts[2]).is_file():
                path = Path(parts[2]).resolve()
                dependencies[str(path)] = sha256(path)
    return {"directory": str(runtime), "libraries": dependencies}


def query_physical_device(library):
    """Query this ICD directly in a fresh process, bypassing system loader choice."""
    class App(C.Structure):
        _fields_ = [("type", C.c_uint32), ("next", C.c_void_p), ("name", C.c_char_p),
                    ("version", C.c_uint32), ("engine", C.c_char_p), ("engine_version", C.c_uint32),
                    ("api", C.c_uint32)]

    class Instance(C.Structure):
        _fields_ = [("type", C.c_uint32), ("next", C.c_void_p), ("flags", C.c_uint32),
                    ("app", C.POINTER(App)), ("layers", C.c_uint32), ("layer_names", C.c_void_p),
                    ("extensions", C.c_uint32), ("extension_names", C.c_void_p)]

    vk = C.CDLL(str(library))
    get_proc = vk.vk_icdGetInstanceProcAddr
    get_proc.restype = C.c_void_p
    get_proc.argtypes = [C.c_void_p, C.c_char_p]
    handle = C.c_void_p()

    def command(name, result, *arguments):
        address = get_proc(handle, name.encode())
        if not address:
            raise ValueError(f"PS5 host ICD missing {name}")
        return C.CFUNCTYPE(result, *arguments)(address)

    app = App(0, None, b"PS5 offline compiler identity", 0, None, 0, (1 << 22) | (3 << 12))
    create = command("vkCreateInstance", C.c_int32, C.POINTER(Instance), C.c_void_p, C.POINTER(C.c_void_p))
    result = create(C.byref(Instance(1, None, 0, C.pointer(app), 0, None, 0, None)), None, C.byref(handle))
    if result:
        raise ValueError(f"PS5 host ICD instance creation failed: {result}")
    try:
        enumerate_devices = command("vkEnumeratePhysicalDevices", C.c_int32, C.c_void_p,
                                    C.POINTER(C.c_uint32), C.c_void_p)
        count = C.c_uint32()
        if enumerate_devices(handle, C.byref(count), None) or count.value != 1:
            raise ValueError("PS5 host ICD must expose exactly one compatibility profile")
        device = C.c_void_p()
        if enumerate_devices(handle, C.byref(count), C.byref(device)):
            raise ValueError("PS5 host ICD device enumeration failed")
        properties = C.create_string_buffer(4096)
        command("vkGetPhysicalDeviceProperties", None, C.c_void_p, C.c_void_p)(device, properties)
        api, driver, vendor, device_id, device_type = struct.unpack_from("<5I", properties.raw)
        name = properties.raw[20:276].split(b"\0")[0].decode()
        extensions = command("vkEnumerateDeviceExtensionProperties", C.c_int32, C.c_void_p, C.c_char_p,
                             C.POINTER(C.c_uint32), C.c_void_p)
        extension_count = C.c_uint32()
        if extensions(device, None, C.byref(extension_count), None):
            raise ValueError("PS5 host ICD extension enumeration failed")
        extension_data = C.create_string_buffer(extension_count.value * 260)
        if extensions(device, None, C.byref(extension_count), extension_data):
            raise ValueError("PS5 host ICD extension enumeration failed")
        names = sorted(extension_data.raw[i * 260:i * 260 + 256].split(b"\0")[0].decode()
                       for i in range(extension_count.value))
        if vendor != 0x1002 or device_id != 0 or "PlayStation 5" not in name:
            raise ValueError(f"unexpected PS5 host compiler device: {name} {vendor:04x}:{device_id:04x}")
        return {"api_version": api, "driver_version": driver, "vendor_id": vendor, "device_id": device_id,
                "device_type": device_type, "device_name": name, "pipeline_cache_uuid": properties.raw[276:292].hex(),
                "extensions": names, "profile": "shared-ps5-compatibility", "gpu_execution": False}
    finally:
        command("vkDestroyInstance", None, C.c_void_p, C.c_void_p)(handle, None)


def validate_host_icd(driver):
    """Revalidate artifacts and pinned inputs before use or reuse of the host ICD."""
    saved = json.loads(Path(driver["provenance"]).read_text())
    pin = read_pin()
    if (saved.get("schema") != 1 or saved.get("revision") != pin["mesa"]["revision"]
            or saved.get("patch_set_sha256") != pin["patch_set_sha256"]
            or saved.get("options") != host_options(pin)
            or saved.get("console_archive", {}).get("sha256") != pin["artifact"]["sha256"]):
        raise ValueError("host ICD provenance does not match pinned compiler inputs")
    for name in ("icd", "library"):
        if Path(driver[name]).resolve() != Path(saved[name]).resolve() or sha256(saved[name]) != saved[name + "_sha256"]:
            raise ValueError(f"host ICD {name} artifact changed")
    source = Path(saved["headers"]).parent
    source_record = json.loads((source.parent / "source.json").read_text())
    if source_record["sha256"] != saved["source_sha256"] or source_digest(source, source_record["files"]) != saved["source_sha256"]:
        raise ValueError("host compiler source contents changed")
    if saved.get("host_overlay_sha256") != HOST_OVERLAY_SHA256:
        raise ValueError("host-only platform overlay differs")
    for name, expected in pin["toolchain"]["host_clc"].items():
        verify_tool(saved["clc_tools"][name]["path"], expected)
    if "host_dependencies" in saved:
        dependency = saved["host_dependencies"]
        if (sha256(dependency["package_path"]) != dependency["sha256"]
                or source_digest(Path(dependency["prefix"]), dependency["files"]) != dependency["files_sha256"]):
            raise ValueError("host dependency artifacts changed")
    for path, digest in saved.get("clc_runtime", {}).get("libraries", {}).items():
        if sha256(path) != digest:
            raise ValueError(f"CLC runtime library changed: {path}")
    for path, digest in saved.get("runtime_libraries", {}).items():
        if sha256(path) != digest:
            raise ValueError(f"host ICD runtime library changed: {path}")
    build = Path(saved["library"]).parents[3]
    if "effective_options" in saved and validate_build_configuration(build, pin) != saved["effective_options"]:
        raise ValueError("effective host build options changed")
    for name, expected in saved["generated_clc"].items():
        if not (build / name).is_file() or sha256(build / name) != expected:
            raise ValueError(f"CLC generated input differs from console build: {name}")
    verify_serialized_nir(build, Path(saved["console_archive"]["path"]))
    original_helpers = {name: hashlib.sha256(data).hexdigest() for name,data in
                        serialized_nir_arrays(Path(saved["console_archive"]["path"])).items()}
    if saved.get("archive_generated_nir", original_helpers) != original_helpers:
        raise ValueError("original console generated helper fingerprint changed")
    saved["archive_generated_nir"] = original_helpers
    verify_console_archive(Path(saved["console_archive"]["path"]), pin)
    icd = json.loads(Path(saved["icd"]).read_text())
    if Path(icd["ICD"]["library_path"]).resolve() != Path(saved["library"]).resolve():
        raise ValueError("host ICD JSON points at a different library")
    return dict(saved, provenance=str(Path(driver["provenance"]).resolve()))


def ensure_host_icd(mesa_checkout: Path, workdir: Path):
    pin = read_pin()
    archive = Path(os.environ.get("PS5_DEPS") or ROOT / "deps") / pin["artifact"]["path"]
    console = verify_console_archive(archive, pin)
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        provenance = workdir / "provenance.json"
        if provenance.is_file():
            saved = json.loads(provenance.read_text())
            return validate_host_icd(dict(saved, provenance=str(provenance)))
        tools = clc_tools(workdir, pin)
        runtime = clc_runtime(workdir, tools)
        source_record = export_source(Path(mesa_checkout).resolve(), workdir, pin)
        source_record["host_overlay_sha256"] = "none"
        source, build = workdir / "source", workdir / "build"
        stage_zlib(source, pin)
        dependencies = host_dependencies(workdir)
        options = host_options(pin)
        env = clean_environment()
        meson, ninja = find_executable("meson"), find_executable("ninja")
        env.update(CC=find_executable("clang-21"), CXX=find_executable("clang++-21"),
                   CC_LD="lld", CXX_LD="lld", PKG_CONFIG_PATH=dependencies["pkg_config_path"],
                   LD_LIBRARY_PATH=runtime["directory"],
                   PATH=os.pathsep.join((str(workdir / "tools"), str(Path(meson).parent), os.environ["PATH"])))
        # A partial build can resume only with the same exact declared recipe.
        recipe = {"options": options, "CC": env["CC"], "CXX": env["CXX"], "CC_LD": "lld", "CXX_LD": "lld",
                  "meson": meson, "ninja": ninja, "PKG_CONFIG_PATH": dependencies["pkg_config_path"]}
        recipe_file = workdir / "build-recipe.json"
        record_build_recipe(build, recipe_file, recipe)
        with (workdir / "build.log").open("a") as log:
            if not (build / "build.ninja").is_file():
                subprocess.run([meson, "setup", str(build), str(source), "--wrap-mode=nodownload", *options],
                               env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            effective = validate_build_configuration(build, pin)
            subprocess.run([ninja, "-C", str(build), build_jobs(), "src/poly/cl/libpoly.cpp", "src/amd/vulkan/libradv_cl.cpp"],
                           env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            bind_serialized_nir(build, archive)
            subprocess.run([ninja, "-C", str(build), build_jobs(), "src/amd/vulkan/libvulkan_radeon.so"],
                           env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        verify_serialized_nir(build, archive)
        generated_clc = {name: sha256(build / name) for name in CLC_FILES}
        library = build / "src/amd/vulkan/libvulkan_radeon.so"
        icd = workdir / "ps5-host-icd.json"
        icd.write_text(json.dumps({"file_format_version": "1.0.0", "ICD": {
            "library_path": str(library), "api_version": "1.4.354"}}, indent=2) + "\n")
        query_env = clean_environment()
        query_env["RADV_DEBUG"] = "nongg"
        linked = subprocess.check_output(["ldd", str(library)], env=query_env, text=True)
        if "not found" in linked:
            raise ValueError("host ICD runtime library is unresolved: " + linked)
        runtime_libraries = {}
        for line in linked.splitlines():
            fields = line.strip().split()
            if len(fields) >= 3 and fields[1] == "=>" and Path(fields[2]).is_file():
                path = Path(fields[2]).resolve()
                runtime_libraries[str(path)] = sha256(path)
        physical = json.loads(subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
                                                       "--query", str(library)], env=query_env, text=True))
        python = shutil.which("python3", path=env["PATH"])
        python_modules = json.loads(subprocess.check_output([python, "-c",
            "import json,sys,mako,yaml,packaging; print(json.dumps({'executable':sys.executable,"
            "'version':sys.version,'mako':mako.__version__,'yaml':yaml.__version__,'packaging':packaging.__version__}))"],
            env=env, text=True))
        saved = {"schema": 1, "revision": pin["mesa"]["revision"], "git_tree": source_record["git_tree"],
                 "patch_set_sha256": pin["patch_set_sha256"], "source_sha256": source_record["sha256"],
                 "host_overlay_sha256": HOST_OVERLAY_SHA256,
                 "options": options, "headers": str(source / "include"), "clc_tools": tools,
                 "host_dependencies": dependencies,
                 "clc_runtime": runtime,
                 "runtime_libraries": runtime_libraries,
                 "console_archive": console, "library": str(library), "library_sha256": sha256(library),
                 "icd": str(icd), "icd_sha256": sha256(icd), "physical_device": physical,
                 "runtime_environment": {"RADV_DEBUG": "nongg"},
                 "python": python_modules,
                 "effective_options": effective, "generated_clc": generated_clc,
                 "archive_generated_nir": {name: hashlib.sha256(data).hexdigest() for name,data in serialized_nir_arrays(archive).items()},
                 "host_tools": {name: {"path": path, "sha256": sha256(path),
                                       "version": subprocess.check_output([path, "--version"], text=True).splitlines()[0]}
                                for name, path in (("CC", env["CC"]), ("CXX", env["CXX"]), ("meson", meson), ("ninja", ninja))}}
        provenance.write_text(json.dumps(saved, indent=2) + "\n")
        return validate_host_icd(dict(saved, provenance=str(provenance)))
    finally:
        verify_console_archive(archive, pin)


def archive_members(archive):
    """Read regular GNU ar members without executing any contained binary."""
    data = Path(archive).read_bytes()
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("not a regular ar archive")
    result, names, offset = {}, b"", 8
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) != 60 or header[58:60] != b"`\n":
            raise ValueError("truncated ar member")
        size = int(header[48:58])
        name = header[:16].decode().strip()
        payload = data[offset + 60:offset + 60 + size]
        if len(payload) != size:
            raise ValueError("truncated ar payload")
        offset += 60 + size + size % 2
        if name == "//":
            names = payload
        elif name.startswith("/") and name[1:].isdigit():
            start = int(name[1:])
            name = names[start:names.index(b"/\n", start)].decode()
            key, occurrence = name, 1
            while key in result:
                occurrence += 1
                key = name + "#" + str(occurrence)
            result[key] = payload
        elif name != "/":
            name = name.rstrip("/")
            key, occurrence = name, 1
            while key in result:
                occurrence += 1
                key = name + "#" + str(occurrence)
            result[key] = payload
    return result


def elf_sections(data):
    """Return ELF64 section payloads, flags and declared size for provenance."""
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("archive member is not little-endian ELF64")
    offset = struct.unpack_from("<Q", data, 40)[0]
    stride, count, strings = struct.unpack_from("<3H", data, 58)
    headers = [struct.unpack_from("<IIQQQQIIQQ", data, offset + i * stride) for i in range(count)]
    table = headers[strings]
    names = data[table[4]:table[4] + table[5]]
    result = {}
    for header in headers:
        name = names[header[0]:names.index(b"\0", header[0])].decode()
        payload = b"" if header[1] == 8 else data[header[4]:header[4] + header[5]]
        if header[1] != 8 and len(payload) != header[5]:
            raise ValueError("truncated ELF section")
        result[name] = {"data": payload, "flags": header[2], "size": header[5]}
    return result


def serialized_nir_arrays(archive):
    result = {}
    for member in archive_members(archive).values():
        for name, section in elf_sections(member).items():
            match = re.fullmatch(r"\.rodata\._ZZ(\d+)(\w+)E10impl_0_nir", name)
            if not match:
                continue
            function = match[2][:int(match[1])]
            if function in result or not section["data"] or len(section["data"]) % 4:
                raise ValueError("invalid or duplicate serialized helper: " + function)
            result[function] = section["data"]
    if not result:
        raise ValueError("archive has no serialized NIR helpers")
    return result


def generated_nir_arrays(text):
    arrays = []
    functions = list(re.finditer(r"\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{", text))
    for match in re.finditer(r"static const uint32_t impl_0_nir\[\d+\] = \{.*?\};", text, re.S):
        function = next((item[1] for item in reversed(functions) if item.start() < match.start()), None)
        if not function:
            raise ValueError("generated helper has no function")
        arrays.append((function, match))
    return arrays


def replace_serialized_nir(text, originals):
    """Keep generated source wrappers, restore the pinned archive's NIR bytes."""
    arrays = generated_nir_arrays(text)
    if {name for name, _ in arrays} != set(originals) or len(arrays) != len(originals):
        raise ValueError("generated helper names differ from pinned archive")
    for function, match in reversed(arrays):
        data = originals[function]
        if len(data) % 4:
            raise ValueError("unaligned serialized NIR helper")
        words = struct.unpack("<" + "I" * (len(data) // 4), data)
        lines = [", ".join(f"0x{value:08x}" for value in words[i:i + 8]) for i in range(0, len(words), 8)]
        replacement = f"static const uint32_t impl_0_nir[{len(words)}] = {{\n      " + ",\n      ".join(lines) + "\n   };"
        text = text[:match.start()] + replacement + text[match.end():]
    return text


HELPER_MEMBERS = {
    "src/poly/cl/libpoly.cpp": "meson-generated_.._.._cl_libpoly.cpp.o",
    "src/amd/vulkan/libradv_cl.cpp": "meson-generated_.._libradv_cl.cpp.o",
}


def bind_serialized_nir(build, archive):
    members = archive_members(archive)
    for relative, member in HELPER_MEMBERS.items():
        originals = {}
        for name, section in elf_sections(members[member]).items():
            match = re.fullmatch(r"\.rodata\._ZZ(\d+)(\w+)E10impl_0_nir", name)
            if match:
                originals[match[2][:int(match[1])]] = section["data"]
        path = Path(build) / relative
        text = path.read_text()
        replacement = replace_serialized_nir(text, originals)
        if replacement != text:
            path.write_text(replacement)


def verify_serialized_nir(build, archive):
    originals = serialized_nir_arrays(archive)
    actual = {}
    for relative in HELPER_MEMBERS:
        text = (Path(build) / relative).read_text()
        for function, match in generated_nir_arrays(text):
            values = re.findall(r"0x([0-9a-fA-F]+)", match[0])
            actual[function] = struct.pack("<" + "I" * len(values), *(int(value, 16) for value in values))
    if actual != originals:
        raise ValueError("generated serialized NIR differs from pinned console archive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesa-checkout", type=Path, default=Path(os.environ.get("PS5_MESA_FORK") or ROOT.parent / "PS5_Mesa"))
    parser.add_argument("--workdir", type=Path, default=ROOT / "work/ps5-offline-driver")
    parser.add_argument("--query", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    result = query_physical_device(args.query) if args.query else ensure_host_icd(args.mesa_checkout, args.workdir)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"PS5 host compiler: {error}") from error
