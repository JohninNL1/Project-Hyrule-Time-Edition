// Runtime policy admission for the PC-generated selection coverage proof.
#pragma once

#include <charconv>
#include <cstdlib>
#include <map>
#include <optional>
#include "compat/hyrule_env.h"
#include "prepared_record_hashes.h"

namespace mkwvk::prepared_selection {
namespace detail {

inline bool hex(std::string_view text, size_t width) {
    return text.size() == width && text.find_first_not_of("0123456789abcdef") == text.npos;
}

// The v1 manifests contain JSON objects, strings, unsigned integers, and
// booleans. Reject duplicate or escaped keys to keep each field unambiguous.
struct Value {
    std::map<std::string_view, Value> fields;
    std::string_view atom;

    const Value& operator[](std::string_view key) const {
        static const Value missing;
        const auto found = fields.find(key);
        return found == fields.end() ? missing : found->second;
    }

    std::string_view string() const {
        return atom.starts_with('"') ? atom.substr(1, atom.size() - 2) : std::string_view{};
    }

    std::optional<uint64_t> number() const {
        if (atom.empty()) return std::nullopt;
        uint64_t value = 0;
        const auto end = atom.data() + atom.size();
        const auto read = std::from_chars(atom.data(), end, value);
        return read.ec == std::errc{} && read.ptr == end ? std::optional{value} : std::nullopt;
    }
};

class Reader {
    std::string_view input;
    size_t at = 0;

    void whitespace() {
        while (at < input.size() && std::string_view(" \r\n\t").find(input[at]) != input.npos) ++at;
    }

    bool take(char token) {
        if (at == input.size() || input[at] != token) return false;
        ++at;
        return true;
    }

    std::string_view string() {
        const size_t start = at;
        if (!take('"')) return {};
        while (at < input.size()) {
            const auto c = static_cast<unsigned char>(input[at++]);
            if (c == '"') return input.substr(start, at - start);
            if (c < 0x20 || c >= 0x7f) return {};
            if (c != '\\') continue;
            if (take('u')) {
                if (input.size() - at < 4 ||
                    input.substr(at, 4).find_first_not_of("0123456789abcdefABCDEF") != input.npos) return {};
                at += 4;
            } else {
                if (at == input.size() || std::string_view("\"\\/bfnrt").find(input[at]) == input.npos) return {};
                ++at;
            }
        }
        return {};
    }

    bool value(Value& out, unsigned depth) {
        if (at == input.size()) return false;
        if (input[at] == '{') return object(out, depth);
        if (input[at] == '"') {
            out.atom = string();
            return !out.atom.empty();
        }
        for (const std::string_view literal : {"true", "false", "null"}) {
            if (!input.substr(at).starts_with(literal)) continue;
            out.atom = input.substr(at, literal.size());
            at += literal.size();
            return true;
        }
        const size_t start = at;
        while (at < input.size() && input[at] >= '0' && input[at] <= '9') ++at;
        out.atom = input.substr(start, at - start);
        return !out.atom.empty() && (out.atom.size() == 1 || out.atom.front() != '0');
    }

    bool object(Value& out, unsigned depth) {
        if (depth >= 16 || !take('{')) return false;
        whitespace();
        if (take('}')) return true;
        for (;;) {
            const auto token = string();
            if (token.empty() || token.find('\\') != token.npos) return false;
            whitespace();
            if (!take(':')) return false;
            whitespace();
            const auto [field, inserted] = out.fields.try_emplace(token.substr(1, token.size() - 2));
            if (!inserted || !value(field->second, depth + 1)) return false;
            whitespace();
            if (take('}')) return true;
            if (!take(',')) return false;
            whitespace();
        }
    }

public:
    explicit Reader(std::string_view bytes) : input(bytes) {}

    bool read(Value& out) {
        whitespace();
        if (!object(out, 0)) return false;
        whitespace();
        return at == input.size();
    }
};

inline bool read_small(const std::string& path, size_t limit, std::string& text) {
    std::unique_ptr<FILE, int(*)(FILE*)> file(std::fopen(path.c_str(), "rb"), std::fclose);
    if (!file) return false;
    text.resize(limit + 1);
    const size_t size = std::fread(text.data(), 1, text.size(), file.get());
    if (!size || size > limit || std::ferror(file.get())) return false;
    text.resize(size);
    return true;
}

inline bool complete(const Value& object, uint64_t schema = 1) {
    return object["schema"].number() == schema && object["complete"].atom == "true";
}

// Selection proof and native report schema 2: compute search coverage (global_table_eligibility.h). A
// schema 1 proof never checked that reachable compute programs carry their twins, and passed packages
// that exit on PS5 when the table path asks for one.
inline constexpr uint64_t kCoverageSchema = 2;

inline bool same_file(const Value& completed, const Value& proven, std::string_view digest) {
    const auto size = completed["size"].number();
    return hex(digest, 64) && size && *size && size == proven["size"].number() &&
           completed["sha256"].string() == digest && proven["sha256"].string() == digest;
}
} // namespace detail

inline const char* coverage_error(const std::string& dir, uint64_t stamp, uint64_t seed_programs,
                                  uint64_t seed_stages, uint64_t records, std::string_view programs_manifest,
                                  std::string_view driver_manifest_sha) {
    using namespace detail;
    constexpr char coverage[] = "selection-coverage.json";
    std::string sealed_bytes, proof_bytes;
    Value sealed, proof;
    if (!read_small(dir + "/completion.json", 16u << 10, sealed_bytes) ||
        !Reader(sealed_bytes).read(sealed) || !complete(sealed) || sealed["program_cache_format"].number() != 2)
        return "completion.json is missing or invalid";
    if (!read_small(dir + "/" + coverage, 96u << 10, proof_bytes))
        return "selection coverage proof is missing or invalid";
    const auto& sealed_files = sealed["files"];
    const auto& sealed_proof = sealed_files[coverage];
    if (sealed_proof["size"].number() != proof_bytes.size() ||
        sealed_proof["sha256"].string() != prepared_hashes::sha256(proof_bytes.data(), proof_bytes.size()))
        return "selection coverage proof differs from completion.json";
    if (!Reader(proof_bytes).read(proof) || !complete(proof, kCoverageSchema))
        return "selection coverage proof is incomplete or malformed";

    const auto& identity = proof["identity"];
    const auto& expected = identity["expected"];
    const auto& native = proof["native"];
    const auto& inventory = sealed["programs"];
    const auto& sealed_target = sealed["target_identity"];
    const auto& proven_target = identity["target"];
    char stamp_text[17];
    std::snprintf(stamp_text, sizeof stamp_text, "%016llx", static_cast<unsigned long long>(stamp));
    const auto translator = sealed_target["translator_stamp"].string();
    if (inventory["stamp"].string() != stamp_text || sealed_target["cache_stamp"].string() != stamp_text ||
        proven_target["cache_stamp"].string() != stamp_text || expected["cache_stamp"].string() != stamp_text ||
        native["cache_stamp"].string() != stamp_text || !hex(translator, 16) ||
        proven_target["translator_stamp"].string() != translator || expected["translator_stamp"].string() != translator ||
        native["translator_stamp"].string() != translator)
        return "selection coverage target differs from the shader package";

    const auto states = expected["states"].number();
    const auto compute = expected["compute"].number();
    const auto substituted = expected["substituted"].number();
    const auto driver = expected["driver"].number();
    const auto search = expected["search"].number();
    const auto scope = expected["scope"].string();
    const bool map = scope == "map";
    const auto& files = identity["files"];
    if (!complete(native, kCoverageSchema) || (scope != "all" && !map) || native["scope"].string() != scope ||
        native["failed"].number() != 0 || native["capture_match_failures"].number() != 0 ||
        !states || !*states || *states > 1000000 || native["states_expected"].number() != states ||
        expected["seed"].number() != seed_programs ||
        native["seed_expected"].number() != seed_programs || native["seed_checked"].number() != seed_programs ||
        expected["records"].number() != records || native["records_checked"].number() != records ||
        inventory["programs"].number() != seed_programs || inventory["records"].number() != records ||
        inventory["stages"].number() != seed_stages || !substituted || *substituted > records ||
        native["substituted_checked"].number() != substituted || !search || *search > records - *substituted ||
        native["search_records_checked"].number() != search || !native["search_checked"].number() ||
        !compute || *compute > records - *substituted || native["compute_checked"].number() != compute ||
        !driver || !*driver || *driver > records - *substituted || native["driver_checked"].number() != driver)
        return "selection coverage inventory is incomplete";

    // Every compute base the table path can reach has its own twin among the search records.
    const auto compute_search = expected["compute_search"].number();
    if (!compute_search || *compute_search > *search || *compute_search > *compute ||
        native["compute_search_expected"].number() != compute_search ||
        native["compute_search_checked"].number() != compute_search)
        return "selection coverage lacks complete compute search coverage";

    const auto recipes = expected["recipes"].number();
    const auto& provenance = proof["state_provenance"]["coverage"];
    if (!recipes || *recipes > *states || native["recipe_expected"].number() != recipes ||
        native["recipe_checked"].number() != recipes || provenance["states"].number() != states ||
        provenance["plain_recipe"].number() != recipes)
        return "selection coverage recipe inventory is incomplete";
    const uint64_t captured = *states - *recipes;
    const auto captured_checked = native["captured_checked"].number();
    const auto unresolved = native["capture_unresolved"].number();
    if (native["captured_expected"].number() != captured || provenance["captured_or_unknown"].number() != captured ||
        !captured_checked || *captured_checked > captured || !unresolved || *unresolved != captured - *captured_checked ||
        (!map && *unresolved != 0) || native["states_checked"].number() != *recipes + *captured_checked)
        return "selection coverage captured state inventory is incomplete";

    if (map) {
        const uint64_t variants = records - *substituted - *search;
        if (!variants || expected["variants"].number() != variants || native["variants_expected"].number() != variants ||
            native["variants_checked"].number() != variants || native["maps_expected"].number() != states ||
            native["maps_checked"].number() != states)
            return "selection coverage current map inventory is incomplete";
    }

    const auto program_sha = prepared_hashes::sha256(programs_manifest.data(), programs_manifest.size());
    const auto& known = files["known_states.bin"];
    if (!same_file(sealed_files["programs.manifest"], files["programs.manifest"], program_sha) ||
        !same_file(sealed_files["driver.manifest"], files["driver.manifest"], driver_manifest_sha) ||
        known["size"].number() != 16 + 544 * *states ||
        !same_file(sealed_files["known_states.bin"], known, known["sha256"].string()))
        return "selection coverage proof names different shader package inputs";

    // Keep this test identical to canonical_answer's policy switch.
    const char* capture = getenv("RX_VK_CAPTURE");
    const bool strict = env_on("RX_VK_HANDLES_LIVE") || env_on("RX_VK_REGISTER_AT_ONCE") ||
                        (capture && std::atoi(capture) == 0);
    const std::string_view runtime_policy = strict ? "ps5-strict-capture-off-v1" : "ps5-canonical-v1";
    if (expected["matching_policy"].string() != runtime_policy || native["matching_policy"].string() != runtime_policy)
        return "runtime shader selection policy differs from complete PC coverage";
    return nullptr;
}
} // namespace mkwvk::prepared_selection
