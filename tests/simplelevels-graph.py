#!/usr/bin/env python3
"""Exercise an isolated WirePlumber graph. Refuse playback with hardware present."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import time
import wave
import struct

build = Path(sys.argv[1]).resolve()
if len(sys.argv) == 2:
    with tempfile.TemporaryDirectory(prefix="levels-test-") as tmp:
        env = dict(HOME=tmp, PATH=os.environ['PATH'], XDG_RUNTIME_DIR=tmp, PIPEWIRE_RUNTIME_DIR=tmp,
                   ASAN_OPTIONS="detect_leaks=0:halt_on_error=1", UBSAN_OPTIONS="halt_on_error=1",
                   XDG_CONFIG_HOME=tmp, XDG_STATE_HOME=tmp, GIO_USE_VFS="local",
                   DBUS_SYSTEM_BUS_ADDRESS="unix:path="+tmp+"/no-system", NO_AT_BRIDGE="1",
                   GTK_USE_PORTAL="0", GSETTINGS_BACKEND="memory", GDK_BACKEND="x11")
        sys.exit(sp.call(["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()),
                          str(build), "isolated"], env=env, cwd=tmp))

root = Path.cwd()
assert root.name.startswith('levels-test-') and root == Path(os.environ['PIPEWIRE_RUNTIME_DIR'])
processes = []
daemon = None

def run(*args):
    return sp.check_output(args, text=True, timeout=6)

def start(*args, **kw):
    p = sp.Popen(args, **kw)
    processes.append(p)
    return p

def stop(p):
    if p.poll() is None:
        p.terminate()
        p.wait(timeout=5)

def wait(test, timeout=7):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        if daemon and daemon.poll() is not None:
            raise RuntimeError(f'daemon exited {daemon.returncode}')
        try:
            result = test()
            if result:
                return result
        except sp.CalledProcessError:
            pass
        time.sleep(.08)
    print(run('pw-link','-l'), flush=True)
    raise AssertionError('Timed out. Last snapshot '+run(build/'simplelevels-ipc'))

def status(*args):
    line = run(build/'simplelevels-ipc', *map(str,args))
    parts = line.split(' ',15)
    fields = 'monitor cal guard protect limit count slot current raw gain duration dose calibrated above reduction'
    return dict(zip(fields.split(),map(float,parts[:15])),info=parts[-1].strip())

def until(condition):
    return wait(lambda: condition(status()))

def graph():
    return json.loads(run("pw-dump"))

def sinks():
    return {o['info']['props']['node.name']:o['id'] for o in graph()
            if o.get('info',{}).get('props',{}).get('media.class')=='Audio/Sink'}

def create(name, mono=False):
    pos = "MONO" if mono else "FL FR"
    run("pw-cli", "create-node", "adapter",
        "{ factory.name=support.null-audio-sink node.name="+name+
        ' node.description="Test Headphones" media.class=Audio/Sink audio.position=['+pos+
        "] object.linger=true }")
    wait(lambda: name in sinks())

def server():
    pw=start('pipewire')
    wait(lambda: (root/'pipewire-0').exists())
    wp=start('wireplumber')
    time.sleep(.55)
    create('bluez_output.test')
    return pw,wp

def play(target):
    assert set(sinks()) <= {'bluez_output.test','test_wired','simplelevels.protected'}
    assert target in sinks()
    assert not [o for o in graph() if o['type'].endswith(':Device')]
    return start('pw-play','--target',target,'tone.wav')

def exercise_gui(personal=False, power=None):
    xvfb=start('Xvfb','-displayfd','1','-screen','0','1024x800x24','-nolisten','tcp',stdout=sp.PIPE)
    display=':'+xvfb.stdout.readline().decode().strip()
    env=dict(os.environ,DISPLAY=display,DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent')
    if personal:
        env['TEST_PERSONAL']='1'
    if power:
        env['TEST_POWER']=power
    gui=start(build/'simplelevels-gui',env=env)
    assert gui.wait(timeout=12)==0
    stop(xvfb)
    if not power:
        assert status()['guard']

def usage(name):
    def sample():
        vals = Path(f'/proc/{daemon.pid}/stat').read_text().split()
        return (int(vals[13])+int(vals[14]))/os.sysconf('SC_CLK_TCK'),int(vals[23])*os.sysconf("SC_PAGE_SIZE")/1048576
    t = time.monotonic()
    before,_ = sample()
    time.sleep(3)
    after,rss = sample()
    print(f'{name}: {100*(after-before)/(time.monotonic()-t):.2f}% of one CPU, {rss:.1f} MiB RSS',flush=True)

def check():
    global daemon
    for group,setting in [('main','alsa_monitor.enabled=false\nv4l2_monitor.enabled=false\nlibcamera_monitor.enabled=false'),
                          ('bluetooth','bluez_monitor.enabled=false\nbluez_midi_monitor.enabled=false')]:
        path=root/'wireplumber'/(group+'.lua.d')
        path.mkdir(parents=True)
        (path/'89-test.lua').write_text(setting+'\n')
    conf=root/'wireplumber/wireplumber.conf.d'
    conf.mkdir()
    (conf/'89-test.conf').write_text('wireplumber.profiles = { main = { monitor.alsa = disabled monitor.bluez = disabled monitor.v4l2 = disabled monitor.libcamera = disabled } }')
    with wave.open('tone.wav','wb') as f:
        f.setparams((2,2,48000,0,'NONE','NONE'))
        f.writeframes(b''.join(struct.pack('<hh',0,int(12000*math.sin(i*math.pi/24))) for i in range(48000))*45)
    pw,wp=server()
    # Stand in for logind on this private bus. No host sleep or audio devices.
    from gi.repository import Gio, GLib
    bus=Gio.bus_get_sync(Gio.BusType.SESSION)
    def own(name):
        bus.call_sync("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus",
                      "RequestName",GLib.Variant("(su)",(name,0)),None,0,2000,None)
    own("org.freedesktop.login1")
    own("org.kde.StatusNotifierWatcher")
    info=Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.kde.StatusNotifierWatcher">
      <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
      </interface></node>""")
    own("org.freedesktop.Notifications")
    notice_info=Gio.DBusNodeInfo.new_for_xml('<node><interface name="org.freedesktop.Notifications">'
        '<method name="Notify">'+''.join('<arg type="'+t+'" direction="in"/>' for t in
        ["s","u","s","s","s","as","a{sv}","i"])+
        '<arg type="u" direction="out"/></method></interface></node>')
    notices=[]
    def notified(connection,sender,path,interface,method,parameters,invocation):
        notices.append(parameters.unpack()[4])
        invocation.return_value(GLib.Variant("(u)",(1,)))
    bus.register_object("/org/freedesktop/Notifications",notice_info.interfaces[0],notified,None,None)
    registered=[]
    def register(connection,sender,path,interface,method,parameters,invocation):
        registered.append((sender,parameters.unpack()[0]))
        invocation.return_value(None)
    bus.register_object("/StatusNotifierWatcher",info.interfaces[0],register,None,None)
    daemon=start(build/'simplelevelsd',env=dict(os.environ,DBUS_SYSTEM_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"]))
    until(lambda s:s['monitor'] and s['count']==1)
    usage('idle')
    context=GLib.MainContext.default()
    while context.pending():
        context.iteration(False)
    assert registered
    sender,path=registered[-1]
    properties=bus.call_sync(sender,path,"org.freedesktop.DBus.Properties","GetAll",
        GLib.Variant("(s)",("org.kde.StatusNotifierItem",)),None,0,2000,None).unpack()[0]
    assert properties['Title']=='SimpleLevels' and properties['ToolTip'][2]=='SimpleLevels'
    print('OK tray registration and tooltip')
    player=play('bluez_output.test')
    until(lambda s:abs(s['current']+11.74)<.12 and s['duration']>.25)
    assert not status()['dose']
    # Match a known digital average. The display may follow gain changes,
    # but personal estimates must never become calibrated exposure.
    status(4,60,-19.9)
    until(lambda s:abs(s['current']-68.16)<.15)
    assert 'Unverified personal' in run(build/'simplelevels','--status')
    point=status()
    assert point["limit"]==65
    assert not any(point[k] for k in ('cal','guard','protect','dose','calibrated','above')),point
    assert 'simplelevels.protected' not in sinks()
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'0.8')
    until(lambda s:abs(s['current']-(68.16+20*math.log10(s['gain'])))<.2)
    assert 'extrapolated' in run(build/'simplelevels','--status')
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'1')
    until(lambda s:abs(s['current']-68.16)<.2)
    status(6,1)
    until(lambda s:s['slot']==1 and abs(s['current']+11.74)<.15)
    status(6,0)
    until(lambda s:s['slot']==0 and abs(s['current']-68.16)<.15)
    assert status()['dose']==0
    stop(player)
    if shutil.which('Xvfb'):
        exercise_gui(personal=True)
        print('OK personal GTK switch on/off/on and window closure')
        exercise_gui(power='disable')
        assert daemon.wait(timeout=3)==0
        daemon=None
        wait(lambda:'simplelevels.protected' not in sinks())
        assert 'simplelevels.watch' not in run('pw-link','-i')
        assert sp.run([build/'simplelevelsd'],timeout=2).returncode==0
        exercise_gui(power='resume')
        wait(lambda:'simplelevels.protected' not in sinks())
        (root/'simplelevels/disabled').unlink()
        daemon=start(build/'simplelevelsd')
        print('OK disable, reopen disabled, enable with saved profile and disable again')
    else:
        status(3,1)
    until(lambda s:s['guard'] and s['protect'])
    player=play('simplelevels.protected')
    until(lambda s:s['guard'] and abs(s['current']-65)<.15 and s['reduction']>3)
    # Increase physical volume while limiting. The personal estimate stays
    # pinned while the digital output compensates for the reported gain.
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'1.1')
    until(lambda s:s['guard'] and s['gain']>1.2 and abs(s['current']-65)<.15 and s['reduction']>5)
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'1')
    until(lambda s:s['guard'] and s['gain']==1 and abs(s['current']-65)<.15)
    status(2,60)
    until(lambda s:s['limit']==60 and abs(s['current']-60)<.15)
    status(2,65)
    until(lambda s:abs(s['current']-65)<.15)
    assert not any(status()[k] for k in ('cal','dose','calibrated','above'))
    stop(player)
    status(3,0)
    until(lambda s:not s['guard'] and not s['protect'])
    wait(lambda:'simplelevels.protected' not in sinks())
    player=play('bluez_output.test')
    until(lambda s:abs(s['current']-68.16)<.2)
    print('OK personal match, gain, profile isolation, 65 est. dB reduction and no dose')
    status(4,80)
    until(lambda s:s['cal'] and s['current']>97 and s['above']>0)
    status(3,1)
    until(lambda s:s['protect'] and (s['guard'] or 'bypass' in s['info']))
    stop(player)
    until(lambda s:s['guard'])
    run('pw-link','simplelevels.protected:monitor_FL','bluez_output.test:playback_FL')
    until(lambda s:not s['guard'] and 'bypass' in s['info'])
    run('pw-link','-d','simplelevels.protected:monitor_FL','bluez_output.test:playback_FL')
    until(lambda s:s['guard'])
    player=play('simplelevels.protected')
    until(lambda s:abs(s['current']-77)<.2 and s['reduction']>19)
    status(4,60,-19.9)
    time.sleep(.25)
    assert status()['guard'], "Personal mode must not replace active protection"
    usage('active protected')
    for sleep in (True, False):
        bus.emit_signal(None,"/org/freedesktop/login1","org.freedesktop.login1.Manager",
                        "PrepareForSleep",GLib.Variant("(b)",(sleep,)))
        bus.flush_sync()
        time.sleep(.2)
        assert (root/"simplelevels/history.ini").exists()
    until(lambda s:s['guard'] and abs(s['current']-77)<.2)
    print('OK simulated logind suspend/resume')
    status(2,75)
    until(lambda s:abs(s['current']-72)<.2)
    run('wpctl','set-volume',str(sinks()['simplelevels.protected']),'0.25')
    until(lambda s:s['current']<65 and s['current']>60)
    run('wpctl','set-volume',str(sinks()['simplelevels.protected']),'1')
    until(lambda s:abs(s['current']-72)<.25)
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'0.8')
    until(lambda s:not s['cal'] and not s['guard'] and s['current']<-100 and 'muted' in s['info'])
    run('wpctl','set-volume',str(sinks()['bluez_output.test']),'1')
    until(lambda s:s['cal'] and s['guard'] and abs(s['current']-72)<.2)
    if shutil.which('Xvfb'):
        exercise_gui()
        print('OK GUI closure')
    stop(player)
    status(1,1)
    run('pw-cli','destroy',str(sinks()['bluez_output.test']))
    until(lambda s:not s['monitor'] and 'disconnected' in s['info'])
    create('bluez_output.test')
    until(lambda s:s['guard'] and s['limit']==75)
    status(1,0)
    create('test_wired',True)
    run('wpctl','set-default',str(sinks()['test_wired']))
    until(lambda s:s['monitor'] and 'test_wired' in s['info'] and not s['cal'])
    status(6,1)
    until(lambda s:s['slot']==1)
    run('wpctl','set-default',str(sinks()['bluez_output.test']))
    until(lambda s:s['guard'])
    status(3,0)
    until(lambda s:not s['protect'] and not s['guard'])
    wait(lambda:'simplelevels.protected' not in sinks())
    status(3,1)
    until(lambda s:s['guard'])
    stop(daemon)
    daemon=start(build/'simplelevelsd')
    until(lambda s:s['guard'] and s['dose']>0)
    status(5,1)
    time.sleep(.25)
    daemon.kill()
    daemon.wait()
    (root/'simplelevels/history.ini').write_text('[days]\n'+time.strftime('%F')+'=100;100;0.99999995;0;\n')
    daemon=start(build/'simplelevelsd')
    until(lambda s:s['guard'] and s['limit']==75)
    stop(wp)
    stop(pw)
    until(lambda s:not s['monitor'])
    pw,wp=server()
    until(lambda s:s['guard'])
    player=play('simplelevels.protected')
    until(lambda s:s['guard'] and abs(s['current']-72)<.2)
    stop(player)
    while context.pending():
        context.iteration(False)
    assert any('100%' in message for message in notices),notices
    print('OK exposure notifications')
    print('OK playback, gain, bypass, exposure, hotplug, mono, default change, daemon and PipeWire restart')
try:
    check()
finally:
    for child in reversed(processes):
        stop(child)
