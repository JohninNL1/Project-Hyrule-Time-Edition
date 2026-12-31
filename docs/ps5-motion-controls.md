# DualSense motion controls

Enable **Motion controls** in the Project Hyrule menu, then use an aiming view that supports the game's gyro. The Lossless profiles enable motion by default with 100% X and Y sensitivity, both inversion axes off, and the standard deadzone. The Motion rows adjust the native filter. `HOS_PS5_GYRO=0` in `hyrule_env.txt` hides the sensors for diagnosis after restart. See [configuration](configuration.md).

## Input path

Player 0's DualSense samples pass from `scePadRead` through the [PS5 pad reader](../host/ps5/platform.c) and [SDL-compatible bridge](../host/ps5/hos_sdl_ps5.c) to the [motion filter](../host/hos_motion.h). The game receives acceleration, angular velocity, rotation and orientation through [`nn::hid::GetSixAxisSensorStates`](../host/nn_hid.c) and applies its own aiming. SpaceAnimalsRecomp's gyro-to-mouse mode informed the pad ABI and stale-sample handling. The integration here feeds the game's native motion interface.

The 120-byte pad sample contains acceleration in G at `0x1c`, angular velocity in rad/s at `0x28`, connection status at `0x4c`, and a timestamp at `0x50`. The bridge converts acceleration to m/s² and passes through rad/s. In the filter, SDL axes `(X,Y,Z)` map to Switch acceleration `(-X,Z,-Y)` in G and angular velocity `(X,-Z,Y)` in turns/s. The filter learns the resting gyro bias and applies its own deadzone, so the pad reader requests that hardware tilt correction and angular-velocity deadband be disabled.

The design follows Plus `bdd0dda7` and reconnect correction `436a478f`. Shell-intercepted samples, disconnects, and read errors invalidate motion. A sampling timestamp must advance within 100 ms to retain validity. The bridge restores the sensor switch on a quick reconnect, including reconnects that reuse a pad handle before the upper layer's next scan. Closing the pad disables its sensors. The frozen-sensor check adapted from upstream Longshot `bca5fab9` requires both sensors to stop changing before it rearms them. A stationary zero-rate gyro can therefore coexist with changing acceleration without repeated resets.

## Verify on PS5

1. Set the pad face up on a table briefly so the filter can learn its bias.
2. Enter an in-game aiming view and check yaw, pitch, both inversion options, sensitivity and resting drift.
3. Turn Motion controls off and confirm moving the pad leaves gyro aim unchanged. Turn it back on and repeat after opening and closing the Shell and after disconnecting and reconnecting the pad.
4. Compare the `ps5: pad: motion:` messages at roughly 3 and 20 seconds after enable. With the pad face up, the expected raw acceleration is approximately `(0,+1,0)` G. The corresponding guest acceleration is approximately `(0,0,-1)` G.

The local tests exercise the reader and bridge through a fake `scePad` service, the production motion filter, and the two-sensor rearm policy. Hardware axis direction, drift and reconnect remain open checks. [Motion regression commands](testing.md#focused-checks).
