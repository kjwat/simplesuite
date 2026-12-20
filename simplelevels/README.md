# SimpleLevels

SimpleLevels monitors one Linux output at a time. It runs locally as your user.
Closing the GTK window leaves the monitor and any enabled reduction running.
Use **Disable** at the top left of the window to stop monitoring, exposure
tracking and loudness reduction. Pause playback first because audio can
switch back to the physical output at full gain. Reopening the window or
logging in again leaves SimpleLevels off. **Enable** resumes with your saved
device settings and history. To keep monitoring while turning off just the
limiter, use **Reduce Loud Sounds** instead.

**Readings are estimates. SimpleLevels cannot guarantee hearing protection.**
Only a properly fitted acoustic measurement system can establish sound pressure
for a particular headphone and fit. The daemon cannot tell whether you are
wearing the headphones.

## Install and run

Use a Linux desktop with PipeWire and WirePlumber. Build requirements are
a C compiler, make, pkg-config, GTK 3.24, GLib/GIO 2.74+, PipeWire 0.3.65+
and its SPA headers. On Ubuntu 24.04 the development packages are
`build-essential pkg-config libgtk-3-dev libglib2.0-dev libpipewire-0.3-dev libspa-0.2-dev`.
Run from the SimpleSuite checkout, as your normal desktop user.

```sh
make simplelevels
./install-simplelevels.sh --copy-built
simplelevels
```

The installer without arguments also builds. It requests administrator
privileges for copying files to /usr/local. It does not install packages.
The Linux `make full` and `make install-full` targets include SimpleLevels.
The systemd user unit is enabled for the installing desktop user if the user
manager is available. Other users can enable it with
`systemctl --user enable --now simplelevels.service`. The installed GUI
also requests this on first launch if the daemon is absent. After updating
a running installation, pause playback and restart the user unit.

For a source-tree run, use `build/simplelevels`. It starts the adjacent
`build/simplelevelsd` when necessary. On desktops without a systemd user
manager the GUI uses the same fallback. For login startup there, add
`/usr/local/bin/simplelevelsd` to your session startup programs. Stop a
manually launched daemon with SIGTERM before switching to the installed
service. A session lock prevents two daemons controlling the same graph.

To remove just this application, pause playback, close the window, and run
`./uninstall-simplelevels.sh`. Other users should disable their user units.
The standalone uninstaller preserves settings and history. SimpleSuite's
uninstaller also recognizes the application and its assets.

## Listening

Connect headphones through SimpleBlue or your normal Bluetooth panel.
Settings offers a SimpleBlue shortcut when it and SimpleTerm are installed.
Automatic selection prefers the default headphone output and can find a
running headphone route when another output is the default. You can pin
a specific output in Settings. Pinning selects what to observe, without
moving playback to another physical device. A disconnected pin waits for
its own route. Select Automatic again to follow the desktop.

The main number uses 125 ms exponential energy averaging. The graph and
average cover the last minute of available samples. Peak is the highest
50 ms equivalent level in that window. The louder ear in each interval
determines the displayed energy. Digital mode shows unweighted RMS at the
sink input in dBFS, referenced to unit sample amplitude. A full-scale
sine reads about −3.01 dBFS. The digital color bands near −12 and −3
dBFS describe signal headroom only. In calibrated mode the amber band
starts 5 dB below the ceiling and red starts 5 dB above it.

## Personal estimate

To use a listening level matched by ear, select **Settings → Level mode →
Personal estimate**. Play the same passage on the same headphones. Match
the volume by ear, leave Ubuntu's output level steady for the passage,
then select **Use average**. Enter the phone's estimated dB reading and
choose **Save personal match**. The average covers up to the last minute.
You can also enter a previously observed digital average at the same gain.

The blue meter shows unverified estimates in dB. Each ear's flat digital
RMS level is shifted by the difference between the phone reading and the
matched digital average. At other output settings the display also adds
20 log10 of the reported linear gain ratio and marks the result as
**extrapolated**. This assumes the reported control tracks the real output.
Bluetooth volume steps, hidden gain, frequency response, fit, different
recordings and matching by ear can all introduce significant errors.
The rolling meter resets on gain changes in this mode.

Turn on **Reduce Loud Sounds** to limit track-to-track jumps on this
personal scale. The initial target is **65 est. dB**, selectable from
50 to 100 in steps of 5. The reducer uses the louder channel's unweighted
RMS and the saved match. It tightens the digital limit when the reported
physical gain rises above the match, and never loosens it below the
matched gain. It only attenuates. Quieter music stays quiet.

This target cannot establish actual sound pressure at your ear. Personal
mode counts listening duration only. Acoustic exposure, time over the
acoustic limit and dose alerts require acoustic calibration. The two
modes remember separate targets. Use a separate pair slot to keep a
previous calibration. Turn reduction off before changing the personal
match. To remove it, save **Digital only**.

## Calibration

Each profile belongs to the Bluetooth address or PipeWire node name, current
route, Bluetooth profile and codec. The identity is hashed locally. A port
change or different codec may need another reference. Analog sockets cannot
identify passive headphones. Use the eight pair slots per route to select
the actual pair when sharing a jack. A Bluetooth speaker can also be called
a headset by the session manager. Confirm the selected name and route.
There is no factory SPL curve for the Soundcore P31i.

1. Select the device and pair. Keep the physical output gain, balance, EQ,
   ANC and headphone mode fixed. Use a suitable calibrated headphone
   coupler or ear simulator. Keep test signals off your ears. Start at low
   output. The application never generates a calibration tone.
2. Choose **Measured reference**. With a stable signal such as a 1 kHz tone,
   take a simultaneous external A-weighted reading and the A-weighted digital
   sink input reading. **Use reading** fills the digital field from the
   current 50 ms interval. Enter the external dBA in the other field.
   Check both ears and repeat at multiple levels and frequencies to assess
   linearity. Use a conservative reference for the louder side. Avoid
   acoustic estimates when a single offset cannot represent the device.
3. Leave correction at zero unless you have a measured correction. Save.
   The estimate uses measured dBA minus digital A-weighted dBFS plus
   correction as its offset. **Known offset** accepts this combined value
   directly. Both methods bind the offset to the current output gain.
4. **Sensitivity per volt** is an alternative for a linear wired system
   with known dB SPL per 1 V RMS sensitivity and measured loaded output
   voltage at the current gain. Enter the voltage per unit digital RMS,
   i.e. measured RMS volts divided by digital RMS amplitude. A 0 dBFS peak
   sine has RMS amplitude 0.7071. The offset is sensitivity plus 20 log10
   of the voltage ratio to 1 V, plus correction. Do not enter dB/mW here.
   This method is especially approximate away from the reference frequency.
5. Choose a reduction margin for uncertainty. The initial 3 dB is a
   configurable engineering allowance, without a statistical confidence
   interpretation. Ear seal, ear anatomy, nonlinear DSP, headphone buttons,
   independent amplifiers and firmware can shift actual levels by more.
   Return to Digital only by disabling reduction and saving that mode.

SimpleLevels reads PipeWire channel, soft, master, mute and monitor controls.
It undoes known monitor gain, including optional monitor channel scaling,
before applying a reference. Where the reported software gain tracks the
output, the power adjustment is the square of the linear gain ratio for
each ear. A difference between the channel and software controls indicates
a separate gain stage. Bluetooth absolute volume may be coupled to the
hardware even when the two controls agree. The app cannot verify the
earbuds' volume law. In calibrated mode, a change in Bluetooth
or separate hardware gain invalidates the estimate and mutes the reduction path until you restore
the reference gain or recalibrate. Ordinary listening volume changes
should use the **SimpleLevels** virtual output. Independent analog or
remote gain changes may be invisible. Check the reference after reconnects.

## Reduce Loud Sounds

Save a personal match or acoustic calibration, then enable the switch.
Personal mode starts at 65 est. dB. Calibrated mode starts at 80 dBA
and offers 75 to 100 dBA in steps of 5. Check for **Reduce Loud Sounds on**
and route apps to **SimpleLevels • Reduce Loud Sounds**.
The daemon requests this default from WirePlumber when the selected physical
output is the default. The graph is

```text
applications → virtual sink with volume → linked stereo reducer → physical sink
                                                                  ↓ monitor
                                                            energy meter
```

The virtual sink's monitor includes its software volume. The reducer
processes both channels with a shared gain. A two-block delay gives about
20 ms lookahead. Each 10 ms block sets an upper gain from the louder
channel and a 0.98 sample peak bound. Calibrated mode uses A-weighted
energy and subtracts the margin. Personal mode uses flat energy without
the acoustic margin. When a physical volume increase is reported,
personal mode recalculates the digital cap immediately. A tighter cap
also applies to the audio already waiting in the lookahead buffer.
A change at the earbuds can precede or escape that notification.

The limiter applies a smooth gain curve between blocks. It keeps up to
1.2 seconds of recent gain reductions to distinguish recurring beats
from isolated hits. After a brief hold, gain recovers slowly between
beats and faster after an isolated peak or a sustained loud passage.
Release is measured in dB per second so deeper attenuation does not
cause faster swells. The ceiling remains in force during recovery.
The limiter never raises quiet music above its input level. It cannot
make every track sound equally loud.
The physical sink monitor measures the resulting mix, including direct
streams. The calibrated meter and limiter use a six-pole bilinear A-weighting
approximation normalized at 1 kHz. High-frequency accuracy falls near
Nyquist. This is neither an instrument certification nor a true-peak limit.

The switch records intent. Check the status and warnings for actual
routing. Apps pinned to the physical sink, direct ALSA access, other
session managers, independently routed devices, another effects sink
or an unsupported layout can bypass the reducer. Move bypassing streams
to SimpleLevels in your mixer. Direct ALSA and independent hardware
playback can also evade detection. Gain events, graph rebuilds, suspend,
service crashes and restarts can leave short gaps. PipeWire may reroute
audio while the service is absent. Pause playback before switching
outputs or changing calibration. Stored intent survives these changes.
The daemon retries connections, rebuilds missing links and reports
detected failures through the GUI, tray and desktop notifications where
available. The application cannot enforce a system-wide acoustic ceiling.

## Exposure model

The [WHO–ITU standard](https://www.who.int/publications/i/item/9789241515276)
and [ITU-T H.870, mode 1](https://www.itu.int/rec/T-REC-H.870-202203-I/en)
give the adult reference of 1.6 Pa²h in seven days, equivalent to
40 hours at 80 dBA. This is a population reference. A value below 100%
does not establish safety for an individual.

For calibrated intervals with duration t in seconds and estimated level L,
the fractional allowance is `sum(t × 10^((L − 80)/10)) / 144000`.
Cumulative exposure is that fraction times 1.6 Pa²h. The reported LAeq
comes from the integrated energy divided by calibrated duration.
An extra 10 dB consumes ten times as much allowance per second.
Time above the selected ceiling uses the setting in effect during playback.
The week includes today and the preceding six local calendar days.
The graphs show seven daily shares and four successive seven-day shares
ending today. Days without a calibrated interval show a dash.

Muted intervals and intervals below −90 dBFS are excluded from listening.
Recognized headphones, pinned routes and calibrated routes count toward
duration. The estimated allowance excludes digital-only time. Unknown
listening outside this application, ambient noise and missing monitoring
periods cannot be accounted for. Settings can enable desktop notifications
on crossing 80% and 100%. Protection failures are reported independently.

## Architecture and data

The C daemon consumes native PipeWire registry, device Route, node Props,
link, port and default metadata events via a GLib main loop. Mono and FL/FR
stereo at graph rates of 32–192 kHz are supported. Other layouts are
reported as unavailable. Passive monitor links avoid requesting playback.
The real-time filters use fixed storage, atomic controls and a single-producer
energy queue. No GUI, subprocess, disk access or allocation occurs in the
sample loop. No audio is recorded to disk. The GTK3 client receives
versioned snapshots over a private Unix sequenced-packet socket. A D-Bus
StatusNotifierItem is registered on compatible desktops.

* `$XDG_CONFIG_HOME/simplelevels/profiles.ini` stores settings and references.
* `$XDG_STATE_HOME/simplelevels/history.ini` stores daily aggregates across devices.
* `$XDG_RUNTIME_DIR/simplelevels.sock` and `simplelevels.lock` coordinate this session.

GLib supplies the usual XDG defaults. History is saved atomically about
every 15 seconds while listening and flushed on shutdown and logind sleep
signals. A crash may lose recent intervals. There is no telemetry.

The [MIT-licensed spl-output-linux](https://github.com/mrayden/spl-output-linux/tree/d53d77c)
was reviewed for its Python pw-record capture, RMS/peak calculations,
per-device calibration curves, volume compensation, SQLite history and
NIOSH dose. SimpleLevels has an independent implementation. No code,
calibration data or UI assets were imported.

## Troubleshooting and tests

```sh
simplelevels --status
systemctl --user status simplelevels.service pipewire.service wireplumber.service
journalctl --user -u simplelevels.service -b
wpctl status
pw-link -l
```

For an unavailable monitor, check the physical sink has monitor ports,
a supported channel layout and nonzero monitor volumes. For no acoustic
reading, check the route, pair slot and reference gain. A pinned device
may need a new selection after a codec change. If a service cannot start,
check the XDG paths are writable and the INI files parse. A running
source-tree daemon must be stopped before using the installed service.

Run `make test-simplelevels` with Python 3, PyGObject, dbus-run-session,
PipeWire tools, WirePlumber and Xvfb. Tests cover tones, dose, stereo
gain ramps and peaks, private virtual outputs, gain and bypass changes,
profile persistence, simulated Bluetooth hotplug and logind signals,
daemon and server restarts, tray and alerts. GTK control and closure tests
run when Xvfb is present. The harness refuses tone playback if hardware
devices are present in the private graph. CPU and RSS are sampled over
short windows, so percentages have coarse resolution. Test physical
reconnection, actual suspend and acoustic output separately on each setup.
