"""The interactive desktop portal works across Wayland and X11 sessions."""
import uuid
from gi.repository import GLib, Gio


def capture(done, fail):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    service = "org.freedesktop.portal.Desktop"
    token = "simpletranslate_" + uuid.uuid4().hex
    sender = bus.get_unique_name()[1:].replace(".", "_")
    path = "/org/freedesktop/portal/desktop/request/" + sender + "/" + token
    request = {}

    def finish():
        if "sub" in request:
            bus.signal_unsubscribe(request.pop("sub"))
            GLib.source_remove(request.pop("timer"))

    def timeout():
        bus.signal_unsubscribe(request.pop("sub"))
        fail("Screen capture timed out. Use your desktop screenshot shortcut and paste.")
        return False

    def response(connection, sender, object_path, interface, signal, params):
        finish()
        code, fields = params.unpack()
        if code or not fields.get("uri"):
            fail("Screen capture cancelled or refused.")
        else:
            file = Gio.File.new_for_uri(fields["uri"])
            if file.get_path():
                done(file.get_path())
            else:
                fail("The screenshot portal returned no local image.")

    def started(conn, result):
        try:
            handle, = conn.call_finish(result).unpack()
            if "sub" in request and handle != path:
                bus.signal_unsubscribe(request["sub"])
                subscribe(handle)
        except GLib.Error as exc:
            finish()
            fail("Screenshot portal unavailable. Paste a capture instead. " + exc.message)

    def subscribe(handle):
        request["sub"] = bus.signal_subscribe(
            service, "org.freedesktop.portal.Request", "Response", handle, None,
            Gio.DBusSignalFlags.NONE, response)
    subscribe(path)
    request["timer"] = GLib.timeout_add_seconds(300, timeout)
    options = {"interactive": GLib.Variant("b", True), "handle_token": GLib.Variant("s", token)}
    bus.call(service, "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Screenshot",
             "Screenshot", GLib.Variant("(sa{sv})", ("", options)), GLib.VariantType.new("(o)"),
             Gio.DBusCallFlags.NONE, 30000, None, started)
