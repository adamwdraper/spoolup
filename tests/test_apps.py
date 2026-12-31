"""Exercise the shipped resources over postMessage, without client settings or hardware."""

import unittest
from datetime import datetime, timezone

try:
    from playwright.sync_api import sync_playwright

    from spoolup.mcp.views import resource
except ImportError:
    raise unittest.SkipTest("install Playwright and the MCP extra")

HOST = """
<html><body><iframe style="width:320px;height:850px"></iframe><script>
const frame=document.querySelector('iframe')
const calls=[]
let hidden=false,fail=false,state='printing',phase='sending',result,done=false
function push(msg){frame.contentWindow.postMessage({jsonrpc:'2.0',...msg},'*')}
function job(){return {host:'demo',access_id:'aaaaaaaa',events_connected:true,temperature_status:'observed',
 job:{state,job_id:'bbbbbbbb',selected_file:'<img onerror=alert(1)>',elapsed_seconds:90,remaining_seconds:0,completion_percent:30},
 temperatures_c:{bed:{actual:calls.length,target:50}},sample_time:new Date().toISOString(),
 terminal:done?{terminal:'completed',evidence:'PrintDone',path:'slice.gcode'}:null}}
window.onmessage=e=>{
 const {id,method,params}=e.data
 if(method==='ui/initialize')push({id,result:{protocolVersion:'2026-01-26',hostCapabilities:{}}})
 if(method==='ui/notifications/initialized')push({method:'ui/notifications/tool-result',params:{structuredContent:result}})
 if(method==='tools/call'){
  const {name}=params
  calls.push([name,Date.now()])
  const r=job()
  if(window.delay && name==="monitor_print"){window.pendingRead=id;return}
  if(name==="monitor_print"){
   if(window.sample)Object.assign(r,window.sample)
   if(window.offline)r.error={code:"disconnected"}
   if(window.lost){
    r.job.job_id=null
    r.job.completion_percent=44
    r.events_connected=false
    r.outcome="uncertain"
   }
  }
  if(window.expire)r.error={code:"access_expired"}
  let meta={}
  if(name==='get_camera'){
   if(fail)r.error={code:'disconnected'}
   r.captured_at=new Date().toISOString()
   meta.snapshot='AA=='
  }
  if(name==='operation_status' && result.setup_tool) {
   if(window.delay)return
   if(params.arguments.operation_id!==result.operation_id)throw Error("Wrong operation")
   push({id,result:{structuredContent:result,isError:!!result.error}})
   return
  }
  if(name==='operation_status')Object.assign(r,{path:result.path,revision:result.revision,sent:calls.length,total:10,phase,received:phase!=='sending',verified:phase==='verified'})
  if(name==='start_print')r.observed=true
  push({id,result:{structuredContent:r,_meta:meta,isError:!!r.error}})
 }
}
</script></body></html>
"""


class Apps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = sync_playwright().start()
        cls.browser = cls.p.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.p.stop()

    def open(self, name, data):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        self.addCleanup(self.assertEqual, errors, [])
        p.clock.install(time=datetime(2026, 1, 1, tzinfo=timezone.utc))
        p.clock.pause_at(datetime(2026, 1, 1, 0, 0, 2, tzinfo=timezone.utc))
        p.set_content(HOST)
        p.evaluate(
            "([html,d])=>{result={...job(),...d};frame.srcdoc=html}",
            [resource("ui://spoolup/" + name)["text"], data],
        )
        f = p.frames[1]
        f.wait_for_selector("h1", timeout=3000)
        self.page = p
        self.f = f
        self.advance(0)
        self.assertTrue(f.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        self.assertNotRegex(f.inner_text("main"), r"SHA-256|[a-f0-9]{64}")
        self.assertEqual(f.locator("#hash, #rev").count(), 0)

    def advance(self, ms):
        self.page.clock.run_for(ms)
        self.page.wait_for_timeout(30)

    def times(self, name):
        return self.page.evaluate("name=>calls.filter(c=>c[0]===name).map(x=>x[1])", name)

    def test_setup_progress(self):
        self.open("setup", dict(setup_tool="provision", operation_id="setup-id", phase="queued"))

        def update(**fields):
            self.page.evaluate("x=>Object.assign(result,x)", fields)
            self.advance(1000)

        update(phase="progress", event={"stage": "download"}, download_bytes=2500000,
               download_total=10000000)
        self.assertIn("25%", self.f.inner_text("#measure"))
        update(phase="waiting", event={"action": "approve_erase"})
        self.assertIn("permanently erases", self.f.inner_text("#hint"))
        self.assertTrue(self.f.locator("#meter").is_hidden())
        for stage in ("writing", "verifying"):
            update(phase="progress", event={"stage": stage, "percent": 100})
            self.assertEqual(self.f.inner_text("#measure"), "100%")
            self.assertIn("Leave the card", self.f.inner_text("#hint"))
        update(event={"stage": "discovery"}, setup_steps=["verifying", "move_card_and_power_on", "discovery"])
        self.assertIn("powered-off Pi", self.f.inner_text("#hint"))
        self.assertEqual(self.f.locator("details").count(), 0)
        self.assertIn("Card ejected", self.f.inner_text("#step"))
        update(phase="waiting", event={"action": "approve_account_setup"})
        self.assertNotIn("powered-off", self.f.inner_text("#hint"))
        update(phase="complete", event={"octoprint_configured": True, "candidates": [{}]})
        self.assertEqual(self.f.inner_text("#step"), "OctoPrint configured")
        count = len(self.times("operation_status"))
        self.advance(5000)
        self.assertEqual(len(self.times("operation_status")), count)
        self.assertTrue(self.page.evaluate("calls.every(c=>c[0]==='operation_status')"))

    def test_setup_stale_teardown_and_cancel(self):
        self.open("setup", dict(setup_tool="connect_printer", operation_id="setup-id",
                                phase="waiting", event={"action": "approve_printer_connection"}))
        self.assertIn("reset", self.f.inner_text("#hint"))
        self.page.evaluate("window.delay=true")
        self.advance(2500)
        self.assertIn("Stale", self.f.inner_text("#status"))
        self.assertFalse(self.f.inner_text("#hint"))
        self.page.evaluate("push({id:55,method:'ui/resource-teardown'})")
        self.advance(0)
        count = len(self.times("operation_status"))
        self.advance(15000)
        self.assertEqual(len(self.times("operation_status")), count)
        self.open("setup", dict(setup_tool="install_image", operation_id="setup-id", phase="queued"))
        self.page.evaluate("Object.assign(result,{phase:'failed',error:{code:'cancelled'},event:{status:'cancelled'}})")
        self.advance(1000)
        self.assertEqual(self.f.inner_text("#step"), "Cancelled")
        self.advance(5000)
        self.assertEqual(len(self.times("operation_status")), 2)

    def test_transfer(self):
        self.open("preview", {"operation_id": "cccccccc", "phase": "queued", "revision": "a" * 64,
                              "start_request_id": "review-fixture", "path": "sample.gcode",
                              "layers": [{"number":1,"paths":[[[1,1,0.2],[6,8,0.2]]]}]})
        self.assertFalse(self.f.locator("#rev").count())
        self.assertFalse(self.f.inner_text("#stamp"))
        for _ in range(3):
            self.advance(800)
        times = self.times("operation_status")
        self.assertGreaterEqual(len(times), 4)
        self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), 1000)
        for phase in ("verifying", "verified"):
            self.page.evaluate("s=>phase=s", phase)
            self.advance(800)
        self.f.evaluate(
            "document.querySelector('#start').click();document.querySelector('#start').click()"
        )
        self.advance(0)
        self.assertEqual(len(self.times("start_print")), 0)
        self.f.locator("#start").press("Enter")
        self.advance(1800)
        self.assertTrue(self.f.locator("#live #state").is_visible())
        self.assertTrue(self.f.locator("#scene").is_visible())
        self.assertNotIn("SHA", self.f.inner_text("body"))
        self.assertEqual(len(self.times("start_print")), 1)
        self.assertEqual(len(self.times("operation_status")), 7)

    def test_preview(self):
        self.open(
            "preview",
            {
                "layers": [{"number": i, "paths": [[[0, 0, 0], [2, 4, 0]]]} for i in [1, 2]],
                "profile": {"volume": {"width": 200, "height": 180, "depth": 200}},
                "revision": "a" * 64, "geometry_revision": "b" * 64,
            },
        )
        self.f.locator("#layer").press("Home")
        self.assertEqual(self.f.inner_text("#index"), "1 / 2")
        self.f.locator("#layer").press("ArrowRight")
        self.assertEqual(self.f.inner_text("#index"), "2 / 2")
        scene = self.f.locator("#scene")
        self.assertEqual(self.f.locator("input").count(), 1)
        self.assertEqual(self.f.inner_text("#host"), "SpoolUp · Print preview · demo")
        self.assertEqual(self.f.inner_text("#stamp"), "")

        def pixels():
            self.advance(35)
            return scene.evaluate("c=>c.toDataURL()")

        initial = pixels()
        scene.hover()
        box = scene.bounding_box()
        mouse = self.page.mouse
        mouse.down()
        mouse.move(box["x"] + 45, box["y"] + 35, steps=4)
        mouse.up()
        rotated = pixels()
        self.assertNotEqual(initial, rotated)
        mouse.wheel(0, -180)
        self.page.wait_for_timeout(80)
        self.assertNotEqual(rotated, pixels())
        scene.dblclick()
        self.assertEqual(initial, pixels())
        self.assertEqual(self.f.inner_text("#index"), "2 / 2")
        self.assertEqual(self.page.evaluate("calls.length"), 0)

    def test_large_review_and_missing_delivery(self):
        from spoolup.mcp.server import tool_result

        layers = [{"number": i, "paths": [[[1, 1, 0.2], [6, 8, 0.2]]]} for i in range(1, 71)]
        response = tool_result(dict(
            kind="slice", operation_id="cccccccc", phase="queued", revision="a" * 64,
            path="sample.gcode", error=None,
            _meta=dict(mesh="A" * 528000, layers=layers, start_request_id="review-fixture"),
        ))
        self.assertIn("preview_gzip", response["_meta"])
        self.assertNotIn("review-fixture", str(response["content"]))
        self.open("preview", {**response["structuredContent"], **response["_meta"]})
        self.advance(50)
        self.assertEqual(self.f.inner_text("#index"), "70 / 70")
        self.assertTrue(self.f.locator("#design").is_visible())
        self.assertTrue(self.f.locator("#start").is_disabled())
        self.page.evaluate("phase='verified'")
        self.advance(1000)
        self.assertTrue(self.f.locator("#start").is_enabled())
        for meta in ({}, {"preview_gzip": "invalid"}):
            self.page.evaluate("meta=>push({method:'ui/notifications/tool-result',params:{_meta:meta}})", meta)
            self.f.wait_for_selector("#status:has-text('Preview data unavailable')")
            self.assertEqual(self.f.locator("#start, #scene").count(), 0)
        self.assertFalse(self.times("start_print"))

    def test_theme_change_preserves_controls(self):
        self.open("preview", {"revision": "fixture", "profile": {"volume": {"width": 200, "depth": 200}},
                              "layers": [{"number": 1, "paths": [[[1,1,0.2],[6,8,0.2]]]}]})
        self.page.emulate_media(color_scheme="dark")
        self.f.wait_for_selector("html.dark", state="attached")
        self.f.locator("#scene").press("ArrowRight")
        self.advance(35)
        before = self.f.evaluate("document.querySelector('canvas').toDataURL()")
        self.page.evaluate("push({method:'ui/notifications/host-context-changed',params:{theme:'light'}})")
        self.f.wait_for_selector("html:not(.dark)", state="attached")
        self.page.evaluate("push({method:'ui/notifications/host-context-changed',params:{theme:'dark'}})")
        self.f.wait_for_selector("html.dark", state="attached")
        self.assertEqual(before, self.f.evaluate("document.querySelector('canvas').toDataURL()"))
        self.f.locator("#scene").press("Home")
        self.advance(35)
        self.assertNotEqual(before, self.f.evaluate("document.querySelector('canvas').toDataURL()"))
        self.assertEqual(self.page.evaluate("calls.length"), 0)

    def test_terminal(self):
        self.open("monitor", {})
        self.page.evaluate("done=true")
        self.advance(5000)
        self.assertEqual(self.f.inner_text("#state"), "Completed")
        self.advance(15000)
        self.assertEqual(len(self.times("monitor_print")), 2)

    def test_monitor_recovers_after_extended_outage(self):
        self.open("monitor", {})
        self.page.evaluate("window.offline=true")
        for _ in range(5):
            self.advance(5000)
        self.assertTrue(self.f.locator("#pause").is_disabled())
        self.assertEqual(self.f.inner_text("#eta"), "ETA —")
        for delay in (10000, 20000, 30000):
            self.advance(delay)
        self.assertIn("retry", self.f.inner_text("#status"))
        self.page.evaluate("window.offline=false;state='paused'")
        self.advance(30000)
        times = self.times("monitor_print")
        self.assertEqual([b - a for a, b in zip(times, times[1:])],
                         [5000] * 5 + [10000, 20000, 30000, 30000])
        self.assertEqual(self.f.inner_text("#state"), "Paused")
        self.assertTrue(self.f.locator("#pause").is_enabled())
        self.page.evaluate("done=true")
        self.advance(5000)
        self.assertEqual(self.f.inner_text("#state"), "Completed")
        self.advance(30000)
        self.assertEqual(len(self.times("monitor_print")), 11)

    def test_retry_now_skips_backoff_and_never_queues_a_second_read(self):
        self.open("monitor", {})
        self.page.evaluate("window.offline=true")
        for _ in range(5):
            self.advance(5000)
        retry = self.f.locator("#retry")
        self.assertTrue(retry.is_enabled())
        self.assertTrue(self.f.locator("#bar").is_hidden())
        self.assertEqual(self.f.inner_text("#pct"), "—")
        self.page.evaluate("window.offline=false;window.delay=true")
        retry.evaluate("b=>{b.click();b.click()}")
        self.advance(0)
        self.assertTrue(retry.is_disabled())
        self.assertEqual(len(self.times("monitor_print")), 7)
        self.page.evaluate("window.delay=false;push({id:window.pendingRead,result:{structuredContent:job()}})")
        self.advance(0)
        self.assertTrue(retry.is_hidden())
        self.assertEqual(self.f.inner_text("#pct"), "30.0%")
        self.advance(5000)
        self.assertEqual(self.page.evaluate("calls.map(c=>c[0])"), ["monitor_print"] * 8)

    def test_replayed_card_waits_for_an_actual_reading(self):
        self.open("monitor", {})
        self.page.evaluate("""window.offline=true
            push({method:'ui/notifications/tool-result',params:{structuredContent:result}})""")
        self.f.locator("#retry:enabled").wait_for()
        self.assertTrue(self.f.locator("#bar").is_hidden())
        self.assertEqual(self.f.inner_text("#pct"), "—")
        self.assertFalse(self.f.inner_text("#timing"))
        self.page.evaluate("window.offline=false;window.sample=job();window.sample.job.completion_percent=0")
        self.f.locator("#retry").evaluate("button=>button.click()")
        self.advance(0)
        self.assertEqual(self.f.inner_text("#pct"), "0.0%")
        self.assertTrue(self.f.locator("#bar").is_visible())
        self.assertTrue(self.f.locator("#retry").is_hidden())

    def test_return_to_chat_requires_fresh_progress(self):
        self.open("monitor", {})
        self.assertEqual(self.f.inner_text("#pct"), "30.0%")
        self.f.evaluate("dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
        self.advance(60000)
        self.assertEqual(len(self.times("monitor_print")), 1)
        self.page.evaluate("window.delay=true")
        self.f.evaluate("dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
        self.advance(0)
        self.assertEqual(len(self.times("monitor_print")), 2)
        self.assertTrue(self.f.locator("#bar").is_hidden())
        self.assertEqual(self.f.inner_text("#pct"), "—")
        self.assertFalse(self.f.inner_text("#timing"))
        self.assertTrue(self.f.locator("#pause").is_disabled())
        self.page.evaluate("""window.delay=false;window.sample=job()
            window.sample.job.completion_percent=null
            window.sample.job.remaining_seconds=null""")
        self.advance(12500)
        self.advance(0)
        self.assertTrue(self.f.locator("#bar").is_hidden())
        self.assertEqual(self.f.inner_text("#pct"), "—")
        self.assertFalse(self.f.inner_text("#eta"))
        self.page.evaluate("window.sample=job();window.sample.job.completion_percent=44")
        self.advance(5000)
        self.assertEqual(self.f.inner_text("#pct"), "44.0%")
        self.assertTrue(self.f.locator("#bar").is_visible())

    def test_lost_identity_keeps_reading_without_controls(self):
        self.open("monitor", {})
        self.page.evaluate("window.lost=true")
        self.advance(5000)
        self.assertIn("unconfirmed", self.f.inner_text("#status"))
        self.assertEqual(self.f.inner_text("#pct"), "44.0%")
        self.assertTrue(self.f.locator("#pause").is_disabled())
        self.advance(5000)
        self.assertEqual(len(self.times("monitor_print")), 3)

    def test_stale_and_expiry(self):
        self.open("monitor", {})
        self.page.evaluate("window.delay=true")
        self.advance(10000)
        self.assertIn("Stale", self.f.inner_text("#status"))
        self.assertTrue(self.f.locator("#pause").is_disabled())
        self.assertEqual(len(self.times("monitor_print")), 2)
        self.page.evaluate("window.delay=false;window.expire=true")
        self.advance(7500)
        self.advance(1000)
        self.assertIn("sign in", self.f.inner_text("#status"))
        self.assertTrue(self.f.locator("#retry").is_hidden())
        count = len(self.times("monitor_print"))
        self.advance(20000)
        self.assertEqual(len(self.times("monitor_print")), count)

    def test_plot_inspection(self):
        self.open("monitor", {})
        self.advance(5000)
        self.f.locator("#zoomPlot").press("Enter")
        self.assertEqual(self.f.locator("#zoomPlot").get_attribute("aria-pressed"), "true")
        self.f.locator("#plot").press("ArrowLeft")
        self.assertIn("Bed", self.f.inner_text("#reading"))
        self.assertIn("elapsed", self.f.inner_text("#timing"))
        self.page.evaluate("""() => {
          const r=job()
          r.current_fault="MINTEMP BED"
          r.temperature_status="unavailable"
          r.temperatures_c={}
          window.sample=r
        }""")
        self.advance(5000)
        self.assertIn("MINTEMP BED", self.f.inner_text("#fault"))

    def test_monitor_heater_colors(self):
        self.open("monitor", {})

        def swatches(keys):
            self.page.evaluate(
                """keys=>{
                  const r=job()
                  r.temperatures_c=Object.fromEntries(keys.map(k=>[k,{actual:40,target:60}]))
                  window.sample=r
                }""", keys,
            )
            self.advance(5000)
            return self.f.locator("#temps p").evaluate_all(
                "rows=>rows.map(row=>getComputedStyle(row,'::before').backgroundColor)"
            )

        keys = ["tool0", "bed", "chamber", "tool1", "tool2"]
        for theme in ("light", "dark"):
            self.page.emulate_media(color_scheme=theme)
            colors = swatches(keys)
            self.assertEqual(len(set(colors)), len(keys))
            self.assertEqual(swatches(["bed", "tool0"]), [colors[1], colors[0]])

    def test_monitor_startup_and_faults(self):
        self.open("monitor", {})
        for state, status, temps, fault, title in [
            ("printing", "observed", {"bed": 42}, None, "Bed below target"),
            ("printing", "observed", {"tool1": 30}, None, "Nozzle 1 below target"),
            ("printing", "observed", {"bed": 36, "tool1": 24}, None, "Heaters below target"),
            ("printing", "observed", {"bed": 59}, None, "Waiting for print progress"),
            ("printing", "age_unknown", {"bed": 22}, None, "Waiting for print progress"),
            ("printing", "stale", {}, None, "Waiting for print progress"),
            ("paused", "observed", {"bed": 30}, None, "Paused"),
            ("error", "unavailable", {}, "MINTEMP BED", "Printer fault"),
            ("error", "unavailable", {}, "printer_error", "Printer fault"),
        ]:
            self.page.evaluate(
                """([state,status,temps,fault])=>{
                  const r=job()
                  r.job.state=state
                  r.job.completion_percent=0
                  r.current_fault=fault
                  r.temperature_status=status
                  r.temperatures_c=Object.fromEntries(Object.entries(temps)
                    .map(([k,actual])=>[k,{actual,target:60}]))
                  window.sample=r
                }""",
                [state, status, temps, fault],
            )
            self.advance(5000)
            self.assertEqual(self.f.inner_text("#state"), title)
            expected = "Bed temperature below minimum · MINTEMP BED" if fault == "MINTEMP BED" else ""
            self.assertEqual(self.f.inner_text("#fault"), expected)

    def test_monitor(self):
        self.open("monitor", {})
        self.f.evaluate("document.querySelector('#camera').click()")
        self.advance(0)
        self.page.evaluate("state='paused';fail=true")
        for _ in range(2):
            self.advance(5000)
        self.assertEqual(self.f.inner_text("#state"), "Paused")
        self.assertIn("disconnected", self.f.inner_text("#camstatus"))
        for key in ("monitor_print", "get_camera"):
            t = self.times(key)
            self.assertEqual([b - a for a, b in zip(t, t[1:])], [5000, 5000])
        self.page.evaluate("fail=false")
        self.advance(5000)
        self.assertEqual(self.f.inner_text("#camstatus"), "Snapshot")
        self.f.evaluate(
            "Object.defineProperty(document,'hidden',{value:true,configurable:true});document.dispatchEvent(new Event('visibilitychange'))"
        )
        self.advance(11000)
        self.assertEqual(len(self.times("monitor_print")), 4)
        self.f.evaluate(
            "delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))"
        )
        self.advance(0)
        self.assertEqual(len(self.times("monitor_print")), 5)
        self.page.evaluate("push({id:55,method:'ui/resource-teardown'})")
        self.advance(15000)
        self.assertEqual(len(self.times("monitor_print")), 5)
        self.assertEqual(len(self.times("get_camera")), 5)

    def test_official_bridge(self):
        from pathlib import Path

        from test_trophy import Trophy

        from spoolup.mcp.server import tool_result

        bundle = Path(".venv/bridge/bundle.js")
        if not bundle.is_file():
            self.skipTest("optional official AppBridge bundle, see docs/development.md")
        fixture = Trophy()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

        def dispatch(params):
            assert params["name"] in {
                "operation_status",
                "confirm_preparation",
                "start_print",
                "monitor_print",
                "get_job",
                "get_camera",
                "control_print",
            }
            return tool_result(fixture.r.call(params["name"], params["arguments"]))

        def show(view, response):
            page = self.browser.new_page()
            self.addCleanup(page.close)
            page.set_default_timeout(5000)
            page.set_content(
                '<iframe sandbox="allow-scripts" style="width:420px;height:900px"></iframe>'
            )
            page.expose_function("tool", dispatch)
            page.add_script_tag(path=str(bundle))
            page.evaluate(
                """async ([html,result])=>{
              const frame=document.querySelector('iframe')
              const w=frame.contentWindow
              const b=window.bridge=new AppBridge(null,{name:"Synthetic",version:"1.0.0"},{serverTools:{}})
              b.oncalltool=p=>window.tool(p)
              b.oninitialized=async()=>{await b.sendToolInput({arguments:{}});await b.sendToolResult(result)}
              await b.connect(new Transport(w,w))
              frame.srcdoc=html
            }""",
                [resource("ui://spoolup/" + view)["text"], tool_result(response)],
            )
            f = page.frames[1]
            f.wait_for_selector("h1")
            return page, f

        from unittest.mock import patch
        from spoolup.mcp import setup

        def dispatch_setup(*args):
            setup.interface.event("progress", stage="connecting_printer")
            setup.interface.event("complete", communication_verified=True)

        with patch.object(setup.cli, "dispatch", side_effect=dispatch_setup) as run:
            initial = fixture.call("connect_printer", request_id="synthetic-connection")
            p, f = show("setup", initial)
            f.get_by_text("Printer communication verified").wait_for()
            self.assertIn("unconfirmed", f.inner_text("#hint"))
            run.assert_called_once()
            p.evaluate("bridge.teardownResource({})")

        preview = fixture.call(
            "prepare_print", preview_only=True, request_id="deferred-review",
            file=str(fixture.slice), estimates=[{"label": "Four inches", "grams": 22.2}],
        )
        p, f = show("preview", preview)
        self.assertIn("22.2", f.inner_text("#compare"))
        self.assertFalse(f.locator("#start").is_visible())
        self.assertFalse(fixture.api.storage)
        f.locator("#scene").evaluate("canvas=>canvas.dataset.original='true'")
        f.locator("#prepare").click()
        f.locator("#start").wait_for()
        self.assertEqual(f.locator("#scene").get_attribute("data-original"), "true")
        self.assertFalse(f.locator("#prepare").is_visible())
        self.assertFalse(fixture.api.file)
        p.evaluate("bridge.teardownResource({})")
        transfer = fixture.call(
            "prepare_print", file=str(fixture.slice), request_id="synthetic-transfer"
        )
        p, f = show("preview", transfer)
        f.locator("#start").click()
        f.get_by_text("Print started ·", exact=False).wait_for()
        p.evaluate("bridge.teardownResource({})")
        status = fixture.call("operation_status", operation_id=transfer["operation_id"])
        self.assertEqual(status["tracked_job"], fixture.api.events.active["job_id"])
        # Returning to the original chat can rebuild Preview from its first response.
        p, f = show("preview", transfer)
        f.locator("#live #pause:enabled").wait_for()
        self.assertEqual(f.locator("#liveStamp").get_attribute("title"), "Run " + status["tracked_job"])
        self.assertTrue(f.locator("#start").is_hidden())
        p.evaluate("bridge.teardownResource({})")
        duplicate = fixture.call(
            "start_print",
            path=status["path"],
            revision=status["revision"],
            access_id=status["access_id"],
            request_id=transfer["_meta"]["start_request_id"],
        )
        self.assertEqual(duplicate["error"]["code"], "duplicate_request")
        p, f = show("monitor", fixture.call("get_job"))
        f.locator("#camera").click()
        f.locator("#photo").wait_for()
        self.assertTrue(
            f.eval_on_selector("#photo", "e=>e.src.startsWith('data:image/jpeg;base64,')")
        )
        f.locator("#pause").click()
        f.get_by_text("Transition observed").wait_for()
        self.assertEqual(fixture.api.state, "Paused")
        p.evaluate("bridge.teardownResource({})")
