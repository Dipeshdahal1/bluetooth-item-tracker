"""Broadcasts commands and hears answers through BlueZ."""
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

import frames

LISTEN_SECONDS = 20  # how long to keep listening after the page last asked how strong the signal is
BLUEZ, ADAPTER = "org.bluez", "/org/bluez/hci0"
PROPS = "org.freedesktop.DBus.Properties"
ADV = "org.bluez.LEAdvertisement1"


class Advert(dbus.service.Object):
    def __init__(self, bus, number, body):
        self.path = f"/tracker/beep/adv{number}"
        self.body = body
        super().__init__(bus, self.path)

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        data = dbus.Array(self.body, signature="y")
        return {
            "Type": "broadcast",
            "ManufacturerData": dbus.Dictionary({dbus.UInt16(frames.COMPANY_ID): data}, signature="qv"),
            "MinInterval": dbus.UInt32(100),
            "MaxInterval": dbus.UInt32(150),
        }

    @dbus.service.method(ADV)
    def Release(self):
        pass


class Radio:
    def __init__(self, secret, state, send_seconds):
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        self.secret, self.state, self.send_seconds = secret, state, send_seconds
        self.bus, self.wanted_until = dbus.SystemBus(), 0
        self.advert, self.timer, self.number, self.discovering = None, None, 0, False
        self.bus.add_signal_receiver(self.on_change, "PropertiesChanged", PROPS, BLUEZ, arg0="org.bluez.Device1")
        self.bus.add_signal_receiver(self.on_added, "InterfacesAdded", "org.freedesktop.DBus.ObjectManager", BLUEZ)

    def iface(self, name):
        return dbus.Interface(self.bus.get_object(BLUEZ, ADAPTER), name)

    def run(self):
        self.prepare()
        GLib.timeout_add_seconds(20, self.prepare)
        GLib.timeout_add_seconds(1, self.keep_listening)
        GLib.MainLoop().run()

    def prepare(self):
        """Turns Bluetooth on, and notices if it goes away later."""
        try:
            if not self.iface(PROPS).Get("org.bluez.Adapter1", "Powered"):
                self.iface(PROPS).Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True))
            if not self.iface(PROPS).Get("org.bluez.Adapter1", "Discovering"):
                self.discovering = False
            self.state.problem = None
        except dbus.DBusException as e:
            self.state.problem = f"The Pi's Bluetooth isn't ready ({e.get_dbus_name()})"
        return True

    def want(self):  # called from the web thread
        """Listen for the tag's beacon for a while."""
        self.wanted_until = time.monotonic() + LISTEN_SECONDS

    def keep_listening(self):
        # A beep command goes first: it uses the radio itself, and listens on its own afterwards.
        if self.advert is None and self.timer is None:
            self.listen(time.monotonic() < self.wanted_until)
        return True

    def send(self, kind):  # called from the web thread
        self.state.new_command(kind)
        GLib.idle_add(self.start, kind, self.state.counter)

    def start(self, kind, counter):
        # The Pi's radio refuses a new broadcast while it is listening, so: stop, wait, broadcast, then listen.
        wait = 700 if self.discovering or self.advert else 0
        self.finish()
        body = frames.build(self.secret, kind, counter)
        self.timer = GLib.timeout_add(wait, self.broadcast, body, 2)
        return False

    def broadcast(self, body, tries):
        self.timer = None
        self.number += 1
        advert = self.advert = Advert(self.bus, self.number, body)

        def ready():
            if self.advert is advert:
                self.listen(True)
                self.timer = GLib.timeout_add_seconds(self.send_seconds, self.timeout)

        def failed(error):
            print("could not broadcast:", error, flush=True)
            if self.advert is not advert:
                return
            self.finish()
            if tries > 1:
                self.timer = GLib.timeout_add(1000, self.broadcast, body, tries - 1)
            else:
                self.state.problem = "The Pi couldn't send the Bluetooth signal. Trying again may work."

        self.iface("org.bluez.LEAdvertisingManager1").RegisterAdvertisement(
            advert.path, {}, reply_handler=ready, error_handler=failed)
        return False
    def timeout(self):
        self.timer = None
        self.finish()
        return False

    def finish(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.advert:
            try:
                self.iface("org.bluez.LEAdvertisingManager1").UnregisterAdvertisement(self.advert.path)
            except dbus.DBusException:
                pass
            self.advert.remove_from_connection()
            self.advert = None
        self.listen(False)

    def listen(self, on):
        if on == self.discovering:
            return
        adapter = self.iface("org.bluez.Adapter1")
        try:
            if on:
                adapter.SetDiscoveryFilter({"Transport": "le", "DuplicateData": dbus.Boolean(True)})
                adapter.StartDiscovery()
            else:
                adapter.StopDiscovery()
        except dbus.DBusException as e:
            print("listening problem:", e, flush=True)
            on = False
        self.discovering = on

    def on_change(self, interface, changed, invalidated):
        self.check(changed)

    def on_added(self, path, interfaces):
        self.check(interfaces.get("org.bluez.Device1", {}))

    def check(self, props):
        body = props.get("ManufacturerData", {}).get(frames.COMPANY_ID)
        if body is None:
            return
        counter = frames.ack_counter(self.secret, bytes(bytearray(body)))
        if counter is not None:
            self.state.ack(counter)
