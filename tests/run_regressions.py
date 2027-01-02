"""Run the focused Project Hyrule host regressions; see docs/testing.md for prerequisites."""
from pathlib import Path
import concurrent.futures
import subprocess
import sys
root=Path(__file__).resolve().parents[1]
headers=str(root/'deps/cpm/vulkanheaders/v1.4.345/include')
checks=[('test_storage_buffer_track.py',[]),('test_early_fragment_tests.py',[]),('test_wb_pending_capture.py',[]),('test_upload_deferral.py',[]),('test_shifted_texture_handle.py',[]),('test_vk_collect_window.py',[]),('test_dummy_views.py',['--headers',headers]),('test_cached_depth_view.py',['--headers',headers]),('test_shaderbatch_early_tests.py',[]),('test_ps5_page_windows.py',[]),('test_storage_binding_start.py',[]),('test_wb_diff_observations_gpu.py',['--headers',headers,'--run'])]
checks += [(name,[]) for name in ['test_ps5_zero_first.py','test_dlss_math.py','test_dlss_actor.py','test_jitter_bias.py','test_fallback_pack.py','test_dispatch_wait.py','test_temporal_history.py','test_mesh_log_counters.py','test_upscale_lod_bias.py','test_capture_spare_admission.py','test_ps5_motion.py','test_motion.py','test_gyro_rearm.py','test_framegen_idle.py','test_framegen_idle_lifetime.py','test_ps5_display_mode.py','test_lossless_pack.py','test_lossless_build.py','test_lossless_integration.py','test_lossless_runtime.py','test_fsr1_runtime.py','test_fsr1_integration.py','test_framegen_fixed_pace.py','test_framegen_fifo_cap.py','test_framegen_camera.py','test_framegen_rules.py','test_play_profiles.py','test_cmpflags.py','test_fpx_sticky.py','test_fastfp_override.py','test_fastfp_regions.py','test_entry_below_locals.py','test_locals_ran_only.py','test_packed_flags_locals.py','test_vbytes.py','test_vfpx_elem.py','test_vecfp.py','test_fpxkeep.py','test_scalarfp.py','test_ocb_preload.py','test_oot_cloth_time.py','test_regmap_marker.py','test_ps5_options_profile.py','test_lossless_assets.py']]
checks += [('test_build_title.py',[]),('test_container_scripts.py',[]),('test_repository_clean.py',[])]
checks += [(name,[]) for name in ['test_texture_ahead.py','test_obj_table_bounded.py','test_video_worker.py','test_global_table_coverage.py','test_global_table_binding.py','test_global_table_ir.py','test_global_table_pool.py','test_global_table_submit.py','test_global_table_twin.py','test_global_table_descriptor_writes.py']]
checks += [(name,[]) for name in ['test_ps5_prepared_startup.py','test_prepared_cache_package.py','test_record_hashes.py','test_prepared_driver_cache.py','test_ps5_terminal_logging.py','test_startup_loading.py','test_loading_assets.py','test_startup_submit_recovery.py','test_startup_loading_vulkan.py','test_prepared_bank_admission.py','test_program_info_wire.py','test_program_stamp_environment.py','test_ps5_offline_driver.py','test_ps5_early_display.py','test_verified_file_hash.py','test_sha256.py','test_prepared_network_substitution.py']]
checks += [(name,[]) for name in ['test_startup_content_submission.py','test_startup_upload_content.py','test_startup_indirect.py','test_startup_health.py','test_ps5_file_permissions.py','test_ps5_private_data.py','test_program_bank_merge.py','test_ps5_driver_cache.py','test_ps5_driver_manifest.py']]
checks += [(name,[]) for name in ['test_ps5_prepared_build.py','test_startup_compaction_content.py','test_driver_recipe.py','test_program_bank_metadata.py','test_offline_build_inputs.py','test_offline_depth_mode.py','test_program_bank_reference.py']]
checks += [('test_translator_fixes.py',[]),('test_lower_mufu_uniform_modifiers.py',[]),('test_sirit_sparse_read.py',['--cxx','clang++','--headers',str(root/'deps/cpm/spirv-headers/vulkan-sdk-1.4.341.0/include')])]
checks += [(name,[]) for name in ['test_strict_binding_cache.py','test_compute_search_cache.py','test_twin_driver_cache.py','test_prepared_play_builds.py','test_driver_reuse.py']]
checks += [(name,[]) for name in ['test_prepared_selection_check.py','test_prepared_selection_policy.py','test_ps5_capture_policy.py','test_selection_coverage.py','test_state_provenance.py','test_prepare_cache_upgrade.py','test_prepared_kernels.py']]
checks += [('test_recorder_fast.py',[]),('test_draw_fast.py',[]),('test_chunk_map.py',[]),('test_bank_words.py',[]),('test_submit_queue.py',[]),('test_barrier_lean.py',[]),('test_drs.py',[]),('test_turbo_reads.py',[]),('test_console_order.py',[]),('test_console_order_hooks.py',[])]
checks += [(name,[]) for name in ['test_lift_stamp.py','test_oot_gameplay_fixes.py','test_host_gameplay_fixes.py','test_nvn_bind_span.py','test_save_kept.py','test_nvn_copy_readers.py','test_audio_mix_biquad.py','test_oot_occ_raster.py','test_lift_guard.py','test_mark_groups_locals.py']]
checks += [(name,[]) for name in ['test_ps5_fast_mem.py','test_ps5_driver_wraps.py','test_env_file_comments.py','test_play_submits.py','test_ps5_cold_store.py','test_guest_pool_table.py','test_texture_rules.py','test_movie_sync.py','test_area_load.py','test_alpha_scan.py']]
checks += [('test_fsr3fi_images.py',['--headers',headers])]
checks += [('test_check_nup.py',[]),('test_nvn_report_value.py',[]),('test_fsr4_room.py',[])]
checks += [('test_pass_kernels.py',[]),('test_perf_combo.py',[]),('test_pgo_carry.py',[])]
checks += [('test_text_lengths.py',[]),('test_ps5_feature_defaults.py',[]),('test_headset_hands.py',[]),('test_headset_game.py',[]),('test_button_guide.py',[]),('test_player_docs.py',[]),('test_headset_arms.py',[]),('test_link_arms.py',[]),('test_picture_modes.py',[]),('test_ps5_light_shadows.py',[]),('test_draw_census.py',[]),('test_co_bytes.py',[]),('test_draw_runs.py',[]),('test_motion_notes.py',[]),('test_fg_motion_shader.py',[]),('test_play_ahead.py',[]),('test_world_cover.py',[]),('test_ps5_qssr_package.py',[]),('test_ps5_qssr_engine.py',[]),('test_ps5_qssr_stream.py',[]),('test_ps5_pssr.py',[]),('test_headset.py',[]),('test_headset_world_shader.py',[])]
checks += [(name,[]) for name in ['test_ps5_surround.py','test_ps5_haptics.py','test_ps5_pad_feel.py','test_ps5_pad_speaker.py','test_ps5_microphone.py']]
def check(item):
 name,args=item
 limit=600 if name in ('test_global_table_ir.py','test_prepared_selection_check.py') else 120
 try:
  r=subprocess.run([sys.executable,'-I','-B',str(root/'tests'/name)]+args,cwd=root,timeout=limit*(2 if jobs>1 else 1),
                   **({'stdout':subprocess.PIPE,'stderr':subprocess.STDOUT} if jobs>1 else {}))
 except subprocess.TimeoutExpired as error:return name,f'no result after {error.timeout:g} s',error.stdout or b''
 return name,r.returncode,r.stdout or b''

# --jobs N: N tests at once, each one's output in one piece as it ends (and twice the time, for the busier machine)
jobs=int(sys.argv[2]) if sys.argv[1:2]==['--jobs'] else 1
failed=[]
if jobs>1:
 with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
  for done in concurrent.futures.as_completed([pool.submit(check,item) for item in checks]):
   name,code,output=done.result()
   print('CHECK '+name+(f': FAILED ({code})' if code else ''),flush=True);sys.stdout.buffer.write(output);sys.stdout.flush()
   if code:failed.append(name)
else:
 for item in checks:
  print('CHECK '+item[0],flush=True)
  if check(item)[1]:failed.append(item[0])
print(f'RESULT: {len(checks)-len(failed)}/{len(checks)} passed; failures: {failed}',flush=True)
raise SystemExit(bool(failed))
