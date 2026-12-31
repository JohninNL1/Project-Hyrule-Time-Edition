# Project Hyrule adaptation

The public AMD FP32 EASU/RCAS headers and initial native glue came through SpaceAnimalsRecomp's FSR1 module. Original source and license pins remain in [SOURCE.txt](SOURCE.txt) and [LICENSE.txt](LICENSE.txt). The embedded header uses the `mkwvk::fsr1::shaders` namespace and is regenerated from the local compute inputs. AMD's spatial math remains attributed to AMD.

The native adapter is [vk_fsr1.cpp](../../vk_fsr1.cpp), [vk_fsr1.h](../../vk_fsr1.h) and the corresponding loader. The serialized presenter supplies its completed slot and real/generated phase. Work runs after generation and before output-size overlays. This port supplies its own format/transfer handling, safe image retirement and fallback admission.

[Runtime and integration fixtures](../../../../tests/test_fsr1_runtime.py) cover the public math and output route. PS5 picture quality, peak memory and sustained cadence still need a matched hardware comparison.
