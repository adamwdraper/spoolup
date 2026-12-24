"""Interactive terminal presentation. Device checks and writes stay in macos."""

import asyncio
import socket
import subprocess
import time
import webbrowser

from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Select, Static

from . import macos, portable
from . import wifi as macwifi


WORDMARK = (
    "███████╗██████╗  ██████╗  ██████╗ ██╗     ██╗   ██╗██████╗",
    "██╔════╝██╔══██╗██╔═══██╗██╔═══██╗██║     ██║   ██║██╔══██╗",
    "███████╗██████╔╝██║   ██║██║   ██║██║     ██║   ██║██████╔╝",
    "╚════██║██╔═══╝ ██║   ██║██║   ██║██║     ██║   ██║██╔═══╝",
    "███████║██║     ╚██████╔╝╚██████╔╝███████╗╚██████╔╝██║",
    "╚══════╝╚═╝      ╚═════╝  ╚═════╝ ╚══════╝ ╚═════╝ ╚═╝",
)


def wordmark(compact):
    if compact:
        return Text.assemble(("S P O O L ", "bold #effaff"), ("U P", "bold #56dbc8"))
    logo = Text(no_wrap=True)
    for i, row in enumerate(WORDMARK):
        if i:
            logo.append("\n")
        logo.append(row[:42], f"rgb({248-7*i},{252-4*i},{255-3*i})")
        logo.append(row[42:], f"rgb({106-12*i},{249-8*i},{218-5*i})")
    return logo


def status_rows(rows):
    colors = {"✓": "#62e5bc", "!": "#ffbb83"}
    return Text("\n").join(
        Text(f"{mark}  {label}", style=colors.get(mark, "")) for mark, label in rows
    )


def button(label, name, kind=""):
    return Button(label, id=name, classes=kind, compact=True, flat=True)


def text(value="", name=None, style=""):
    return Static(value, id=name, classes=style, markup=False)


def field(label, name, value="", hint="", secret=False):
    return Horizontal(
        text(label),
        Input(value, id=name, placeholder=hint, password=secret, compact=True),
        classes="field",
    )


class Wizard(App):
    BINDINGS = [
        Binding("ctrl+c,ctrl+q", "quit", priority=True),
        Binding("escape", "back", priority=True),
    ]
    CSS = """
    Screen { background: #101924; align: center middle; color: #e3eef5; }
    #frame { width: 68; max-width: 100%; height: auto; max-height: 100%;
        border: round #3bbcae; background: #162330; padding: 0 2; }
    #frame.landing { border: none; background: transparent; padding: 0; }
    .centerrow { height: auto; align: center middle; }
    #logo { width: 59; max-width: 100%; }
    #logo.small { width: 13; }
    #version { margin-top: 1; color: #8fa8bc; }
    #needs { height: auto; width: 34; max-width: 100%; }
    #start:focus { background: #56dbc8; color: #09252b; text-style: bold; }
    .page { height: auto; width: 100%; display: none; }
    Static { height: auto; }
    #brand { color: #60d8c9; text-align: center; margin-top: 1; }
    #heading { text-style: bold; color: #ffffff; text-align: center; margin: 1 0; }
    .center { text-align: center; }
    .muted { color: #afc2d0; }
    .good { color: #62e5bc; }
    #summary { width: 100%; height: auto; padding: 1 2;
        background: #1c3041; margin-bottom: 1; }
    #summary.small { padding: 0 1; }
    #cardName { color: #ffffff; text-style: bold; }
    #reviewNetwork { margin-top: 1; }
    #reviewHost { color: #62e5bc; }
    #edit:focus { background: #293e50; color: #effaff; text-style: bold; }
    #install { min-width: 23; }
    .pad { margin: 1 0; }
    .list { margin: 0 2 1 2; }
    .buttons { height: auto; align: center middle; margin-top: 1; }
    Button { border: none; min-width: 9; height: 3; padding: 0 2; margin: 0 1;
        background: #293e50; color: #deebf4; }
    Button.primary { background: #56dbc8; color: #09252b; text-style: bold; }
    Button.link { background: transparent; color: #77d9ed; }
    Button:focus { border: none; text-style: bold underline; background: #e0f9f6; color: #0c2635; }
    Button:hover { border: none; tint: white 20%; text-style: bold underline; }
    .field { height: auto; margin-bottom: 0; }
    .field Static { width: 17; height: 1; }
    .field Input, Select { width: 1fr; }
    Input { height: 1; background: #0e1822; color: #e8faf7; border: none; padding: 0 1; }
    Input:focus { border: none; background: #243f4b; color: #ffffff; }
    #wifiNote { color: #afc2d0; text-align: center; }
    #wifi { height: auto; }
    #address { margin-left: 17; color: #62e5bc; }
    #error { color: #ffbc8b; margin-top: 1; }
    #progress { text-align: center; color: #55ddc7; }
    #busy { text-align: center; color: #65d6c6; margin-top: 1; }
    """
    titles = [
        "Welcome to SpoolUp",
        "Checking your SD card",
        "Customize Setup",
        "Ready to install OctoPi",
        "Installing OctoPi",
        "Power up your Raspberry Pi",
        "Your server is ready!",
        "Find your Raspberry Pi",
        "Insert your SD card",
        "Connect to Wi-Fi",
    ]

    def __init__(self, checks, make_script):
        super().__init__()
        self.checks, self.make_script = checks, make_script
        self.region = portable.region_hint()
        self.imported = macwifi.Network()
        self.step = 0
        self.target = self.script = self.image = None
        self.writing = self.preparing = False
        self.serial = 0
        self.tick = 0
        self.activity = ""

    def compose(self):
        with VerticalScroll(id="frame"):
            yield text("S P O O L U P", "brand")
            yield text(name="heading")
            with Vertical(id="welcome", classes="page"):
                yield Horizontal(text(name="logo"), classes="centerrow")
                yield text("v0.1.0", "version", "center")
                yield text("Get your 3D printer online.", style="center pad")
                with Horizontal(classes="centerrow"):
                    with Vertical(id="needs"):
                        yield text("Before you begin, you’ll need", style="muted")
                        yield text(
                            "✓  Raspberry Pi and power supply\n"
                            "✓  microSD card and reader\n"
                            "✓  Wi-Fi or Ethernet",
                            style="good",
                        )
                yield Horizontal(
                    button("Get Started →", "start", "primary"), classes="buttons"
                )
            with Vertical(id="checks", classes="page"):
                yield text("Checking the SD card…", "results", "list")
                yield Horizontal(
                    button("Retry", "next", "primary"), id="retry", classes="buttons"
                )
            with Vertical(id="config", classes="page"):
                yield field("Hostname", "host", "octopi")
                yield text("http://octopi.local", "address")
                yield Horizontal(
                    text("Network"),
                    Select(
                        [("Wi-Fi", "wifi"), ("Ethernet", "lan")],
                        value="wifi",
                        allow_blank=False,
                        compact=True,
                        id="network",
                    ),
                    classes="field",
                )
                with Vertical(id="wifi"):
                    yield Horizontal(
                        button("Use this Mac’s Wi-Fi", "importWifi", "link"),
                        classes="buttons",
                    )
                    yield text(
                        "Optional: Location and Keychain access. Or type below.",
                        "wifiNote",
                    )
                    yield field("Wi-Fi name", "ssid")
                    yield field(
                        "Wi-Fi password",
                        "wifiPass",
                        hint="WPA2 passphrase",
                        secret=True,
                    )
                    yield field(
                        "Wi-Fi country",
                        "country",
                        value=self.region,
                        hint="Two letters, e.g. US",
                    )
                yield text(
                    "SSH is automatic. Your private key stays on this Mac.",
                    style="pad muted",
                )
                yield Horizontal(
                    button("Back", "previous"),
                    button("Continue", "prepare", "primary"),
                    classes="buttons",
                )
            with Vertical(id="review", classes="page"):
                with Vertical(id="summary"):
                    yield text(name="cardName", style="center")
                    yield text(name="cardInfo", style="center muted")
                    yield text(name="reviewNetwork", style="center")
                    yield text(name="reviewHost", style="center")
                yield text("Installing will erase this SD card.", style="center muted")
                yield Horizontal(
                    button("Back", "edit", "link"),
                    button("Erase & Install", "install", "primary"),
                    classes="buttons",
                )
            with Vertical(id="write", classes="page"):
                yield text(name="tasks", style="list")
                yield text(name="progress", style="pad")
                yield text(
                    "Keep the card inserted. Approve only the drive you reviewed.",
                    style="center muted",
                )
            with Vertical(id="transfer", classes="page"):
                yield text("✓  SD card safely ejected", style="good center")
                yield text(
                    "1.  Insert the card into the powered-off Pi.\n2.  Connect Ethernet if selected, then power.\n3.  Allow several minutes for first boot.",
                    style="list",
                )
                yield text(name="sshHint", style="center muted")
                yield Horizontal(
                    button("Troubleshoot", "help"),
                    button("Finish later", "later"),
                    classes="buttons",
                )
            with Vertical(id="done", classes="page"):
                yield text(
                    "✓  Network connection verified\n✓  OctoPrint responding",
                    style="list good",
                )
                yield text(name="details", style="list")
                yield text(
                    "Confirm this is your Pi before signing in.", style="center muted"
                )
                yield Horizontal(
                    button("Finish", "finish"),
                    button("Open OctoPrint", "browser", "primary"),
                    classes="buttons",
                )
            with Vertical(id="lookup", classes="page"):
                yield text(
                    "Use the hostname or your router’s private IPv4 address. Check power and Wi-Fi, or try Ethernet.",
                    style="pad",
                )
                yield field("Host or IP", "query", "octopi")
                yield Horizontal(
                    button("Back", "backfind"),
                    button("Find OctoPrint", "locate", "primary"),
                    classes="buttons",
                )
            with Vertical(id="insert", classes="page"):
                yield text(
                    "Insert a writable SD card (8 GB or larger) into your Mac’s built-in SD reader. "
                    "Use an SD adapter for a microSD card.",
                    style="list",
                )
            with Vertical(id="connect", classes="page"):
                yield text(
                    "Connect your Raspberry Pi to this Mac’s Wi-Fi.",
                    style="center",
                )
                yield Horizontal(
                    button("Use Current Wi-Fi", "currentWifi", "primary"),
                    classes="buttons",
                )
                yield Horizontal(
                    button("Customize Setup", "customize", "link"),
                    classes="centerrow",
                )
            yield text(name="busy")
            yield text(name="error")

    def on_resize(self, event):
        self.update_logo(event.size)

    def update_logo(self, size):
        compact = size.width < 62 or size.height < 21
        self.query_one("#summary").set_class(compact, "small")
        logo = self.query_one("#logo", Static)
        logo.set_class(compact, "small")
        logo.update(wordmark(compact))

    def on_mount(self):
        self.update_logo(self.size)
        self.go(0)
        self.set_interval(0.12, self.animate_status)

    def say(self, name, value):
        widget = self.query_one("#" + name, Static)
        widget.update(value)
        widget.display = bool(value)

    def val(self, name):
        return self.query_one("#" + name, Input).value

    def animate_status(self):
        if self.activity:
            self.tick += 1
            self.say("busy", "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[self.tick % 8] + "  " + self.activity)

    def go(self, step):
        self.step = step
        self.serial += 1
        self.activity = ""
        self.say("busy", "")
        self.say("error", "")
        self.query_one("#frame").set_class(step == 0, "landing")
        self.query_one("#brand").display = step != 0
        self.say("heading", self.titles[step] if step else "")
        if step == 0:
            self.forget_wifi()
            self.query_one("#wifiPass", Input).value = ""
        for i, page in enumerate(self.query(".page")):
            page.display = i == step
        focus = ["start", "next", "host", "edit", None, "help", "browser", "query", None, "currentWifi"][
            step
        ]
        if focus:
            self.query_one("#" + focus).focus()
        self.query_one("#frame").scroll_home(animate=False)

    def check_card(self):
        self.target = self.image = None
        self.go(1)
        self.say("results", "Checking the SD card…")
        self.query_one("#retry").display = False
        self.run_worker(self.machine(self.serial))

    async def machine(self, serial):
        if serial != self.serial:
            return
        try:
            rows, target = await asyncio.to_thread(self.checks)
        except Exception:
            rows, target = [("!", "Could not inspect the SD reader.")], None
        if serial != self.serial:
            return
        if not target and any(mark == "○" for mark, _ in rows):
            if self.step != 8:
                self.go(8)
            self.activity = "Waiting for an SD card…"
            serial = self.serial
            self.set_timer(1, lambda: self.run_worker(self.machine(serial)))
            return
        if self.step == 8:
            self.go(1)
        self.target = target
        if not target:
            self.say("heading", "Check your SD card")
            self.say("results", status_rows(rows))
            self.show_retry()
            return
        self.preparing = True
        self.say("heading", "SD card detected")
        self.say("results", status_rows(rows))
        try:
            self.image = await asyncio.to_thread(
                portable.prepare, notify=lambda msg: setattr(self, "activity", msg)
            )
            _, current = await asyncio.to_thread(self.checks)
            if current != target:
                self.target = self.image = None
                self.say("heading", "Check your SD card")
                self.say("results", "The card changed or was removed.")
                self.show_retry()
                return
            self.go(9)
        except Exception as exc:
            self.say("results", status_rows([("!", "Could not prepare OctoPi.")]))
            self.say("error", "Check the cached image and pinned release." if isinstance(exc, ValueError)
                     else "Check your connection and available disk space.")
            self.show_retry()
        finally:
            self.preparing = False
            self.activity = ""
            self.say("busy", "")

    def show_retry(self):
        self.query_one("#retry").display = True
        self.query_one("#next").focus()

    def on_input_changed(self, event):
        if event.input.id == "host":
            self.say("address", "http://" + event.value + ".local")
        if (
            event.input.id == "ssid"
            and self.imported.psk
            and self.val("ssid") != self.imported.name
        ):
            self.forget_wifi()

    def forget_wifi(self):
        self.imported = macwifi.Network()
        field = self.query_one("#wifiPass", Input)
        field.parent.display = True
        self.say("wifiNote", "Optional: Location and Keychain access. Or type below.")
        self.query_one("#importWifi", Button).label = "Use this Mac’s Wi-Fi"

    def on_select_changed(self, event):
        self.query_one("#wifi").display = event.value == "wifi"
        if event.value == "lan":
            self.forget_wifi()
            self.query_one("#wifiPass", Input).value = ""

    async def import_wifi(self):
        quick = self.step == 9
        self.query_one("#connect").disabled = True
        if quick:
            self.query_one("#network", Select).value = "wifi"
            self.query_one("#ssid", Input).value = ""
            self.query_one("#wifiPass", Input).value = ""
        self.query_one("#config").disabled = True
        self.say("error", "")
        self.activity = "Check for a macOS Wi-Fi permission prompt…"
        try:
            network = await asyncio.to_thread(macwifi.request)
            self.forget_wifi()
            if network.name:
                self.query_one("#ssid", Input).value = network.name
                self.query_one("#wifiPass", Input).value = ""
            if network.psk:
                self.imported = network
                self.query_one("#wifiPass").parent.display = False
                self.query_one("#importWifi", Button).label = "Enter Wi-Fi manually"
                self.say(
                    "wifiNote", "✓  Saved network selected."
                )
            elif network.name:
                self.say("wifiNote", "Network found. Enter its password below.")
            else:
                self.say("wifiNote", "Network unavailable. Enter Wi-Fi details below.")
            if quick:
                if network.psk:
                    await self.prepare()
                    return
                self.go(2)
            self.query_one("#config").disabled = False
            self.query_one("#wifiPass" if network.name and not network.psk else "#ssid").focus()
        finally:
            self.activity = ""
            self.say("busy", "")
            self.query_one("#connect").disabled = False
            self.query_one("#config").disabled = False
            self.preparing = False

    def on_input_submitted(self, event):
        if event.input.id == "query":
            self.locate()
        else:
            self.screen.focus_next()

    def action_quit(self):
        if not self.writing:
            self.exit()

    def action_back(self):
        if self.writing or self.preparing:
            return
        if self.step == 0:
            self.exit()
            return
        self.script = None
        self.go({3: 2, 2: 9}.get(self.step, 0))

    def on_button_pressed(self, event):
        name = event.button.id
        if self.writing or self.preparing:
            return
        if name in ("edit", "previous", "backfind"):
            self.action_back()
        elif name == "start" or (name == "next" and self.step == 1):
            self.check_card()
        elif name == "help":
            self.go(7)
        elif name == "customize" and self.step == 9:
            self.go(2)
        elif name == "currentWifi" and self.step == 9:
            self.preparing = True
            self.run_worker(self.import_wifi())
        elif name == "importWifi" and self.step == 2:
            if self.imported.psk:
                self.forget_wifi()
                self.query_one("#ssid").focus()
            else:
                self.preparing = True
                self.run_worker(self.import_wifi())
        elif name == "prepare" and self.step == 2:
            self.preparing = True
            self.run_worker(self.prepare())
        elif name == "install" and self.step == 3:
            if self.target and self.script and self.image:
                self.writing = True
                self.run_worker(self.write())
        elif name == "locate":
            self.locate()
        elif name in ("later", "finish"):
            self.exit()
        elif name == "browser" and self.step == 6:
            webbrowser.open(self.url)

    async def prepare(self):
        self.say("error", "")
        self.query_one("#config").disabled = True
        self.activity = "Checking settings and hostname…"
        try:
            host = portable.hostname(self.val("host"))
            wifi = None
            if self.query_one("#network", Select).value == "wifi":
                country = self.val("country").strip().upper()
                if len(country) != 2 or not country.isascii() or not country.isalpha():
                    raise ValueError("Set the two-letter Wi-Fi country.")
                name = self.val("ssid")
                credential = (
                    self.imported
                    if self.imported.psk and self.imported.name == name
                    else self.val("wifiPass")
                )
                wifi = (name, credential, country)
            script = self.make_script(host, wifi)
            try:
                await asyncio.to_thread(socket.getaddrinfo, host + ".local", 80)
            except socket.gaierror:
                pass
            else:
                raise ValueError("That hostname is already in use. Try another name, such as octopi-2.")
            self.activity = "Checking the signed card writer…"
            try:
                await asyncio.to_thread(macos.engine)
            except (OSError, subprocess.SubprocessError) as exc:
                raise ValueError("Install official Raspberry Pi Imager 2.1.0 in Applications.") from exc
            self.script = script
            self.host = host
            card = self.target
            self.say("cardName", f"{ascii(card.label)[1:-1]}  ·  {card.size / 1e9:.1f} GB")
            self.say("cardInfo", f"SD card  ·  /dev/{card.name}")
            network = f"{wifi[0]}  ·  {wifi[2]}" if wifi else "Ethernet"
            self.say("reviewNetwork", network)
            self.say("reviewHost", f"{host}.local")
            self.go(3)
        except ValueError as exc:
            if self.step == 9:
                self.go(2)
            self.say("error", str(exc))
        except Exception:
            self.say(
                "error",
                "Preparation failed. Check the network, key file and free space. No card was written.",
            )
        finally:
            self.preparing = False
            self.activity = ""
            self.say("busy", "")
            self.query_one("#config").disabled = False

    def report(self, stage, pct):
        verify = stage == "Verifying"
        self.say(
            "tasks",
            status_rows([
                ("✓", "Image verified"),
                ("✓" if verify else "›", "Write SD card"),
                ("›" if verify else "○", "Verify installation"),
                ("○", "Confirm safe ejection"),
            ]),
        )
        n = min(30, pct * 30 // 100)
        self.say("progress", "█" * n + "░" * (30 - n) + f"  {pct}%")
        self.activity = stage + " SD card"

    async def write(self):
        token = self.target
        self.imported = macwifi.Network()
        self.query_one("#wifiPass", Input).value = ""
        self.go(4)
        self.report("Writing", 0)
        self.activity = "Rechecking card and waiting for Imager…"
        try:
            await asyncio.to_thread(
                macos.write,
                self.image,
                self.target,
                self.script,
                token,
                lambda stage, pct: self.call_from_thread(self.report, stage, pct),
            )
        except Exception as exc:
            self.go(0)
            self.say(
                "error",
                str(exc)
                if isinstance(exc, ValueError)
                else "Could not verify installation. Check Imager and disk permissions.",
            )
        else:
            self.go(5)
            self.query_one("#query", Input).value = self.host
            self.say("sshHint", f"After boot, use ./setup ssh {self.host}")
            self.locate()
        finally:
            self.script = None
            self.writing = False

    def locate(self):
        try:
            host = portable.address(self.val("query"))
        except ValueError as exc:
            self.say("error", str(exc))
            return
        self.serial += 1
        self.say("error", "")
        self.run_worker(
            self.search(host, self.serial), group="discovery", exclusive=True
        )

    async def search(self, host, serial):
        deadline = time.monotonic() + 300
        self.activity = f"Waiting for {host}…"
        while self.serial == serial and time.monotonic() < deadline:
            try:
                result = await asyncio.to_thread(portable.inspect, host)
            except Exception:
                result = None
            if result:
                try:
                    ip = await asyncio.to_thread(socket.gethostbyname, host)
                except OSError:
                    ip = "Unavailable"
                if serial != self.serial:
                    return
                self.url = f"http://{host}/"
                self.go(6)
                if "login" in result.lower():
                    self.say("heading", "OctoPrint login found")
                self.say("details", f"Address   {self.url}\nIP        {ip}\n\n{result}")
                return
            await asyncio.sleep(3)
        if serial == self.serial:
            self.go(7)
            self.say(
                "error",
                "No OctoPrint response in five minutes. Retry with the Pi’s IP.",
            )
