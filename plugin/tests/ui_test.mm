/* ui_test.mm -- the web editor in a test host window, through the built plugins (#105 key-focus spike).
 *
 * Not a DAW: a plain NSWindow whose content view stands in for the host (it records the key events that reach it).
 * The editors are the real ones, created the way a host creates them:
 *   VST 3  the .vst3 module (SDK hosting classes) -> IEditController::createView("editor") -> attached(NSView)
 *   AU     the installed component -> kAudioUnitProperty_CocoaUI -> the bundle's factory class -> NSView
 * Events are synthetic NSEvents sent through -[NSWindow sendEvent:] (and -performKeyEquivalent:). The window is
 * shown without activating the app, so nothing is taken from the user's keyboard focus.
 *
 * Checks
 *   1. page served from memory (document.title), host -> page parameter display, page drag -> host edit gesture
 *   2. per focus mode 0..3: after clicking the knob, a space bar press reaches the host view or not; Cmd-Z is or is
 *      not claimed by the web view; typing, arrows and Esc in the text field; focus handed back on Esc and on a click
 *      elsewhere. Modes 0..2 are reported (the baseline, to record which mitigations are needed); mode 3, the default,
 *      must pass every check.
 *   3. resize (page request -> host), and 20 open / close cycles: every WKWebView and editor view is deallocated
 *      (weak references), resident memory growth reported
 *
 *   map_ui_test [path.vst3] [--au | --au-bundle path.component] [--cycles 20] [--snap dir] [--quick]
 *     --au: the installed AU; --au-bundle: that AU bundle, registered in this process only (nothing is installed)
 *     --snap: PNGs of each view, from the WKWebView; --quick: key-focus checks in mode 3 only
 */
#import <AudioToolbox/AUCocoaUIView.h>
#import <AudioToolbox/AudioToolbox.h>
#import <Cocoa/Cocoa.h>
#import <OSLog/OSLog.h>
#import <WebKit/WebKit.h>

#include "dk6as6_core.h"   // the 6AS6 tiers' factors (#113), dk_core.h's 12AX7 qualities
#include "map_identity.h"
#include "map_meters.h"
#include "map_params.h"
#include "map_presets.h"

#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include "public.sdk/source/vst/hosting/parameterchanges.h"
#include "public.sdk/source/vst/hosting/plugprovider.h"
#include "public.sdk/source/vst/hosting/processdata.h"

#include <mach/mach.h>
#include <objc/runtime.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <map>
#include <memory>
#include <string>
#include <vector>

using namespace Steinberg;
using namespace Steinberg::Vst;

// ---- the stand-in host view -----------------------------------------------------------------------------------

@interface MapUITestHostView : NSView {
@public
    int keyDowns, keyUps;
    std::string lastChars;
}
@end
@implementation MapUITestHostView
- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)acceptsFirstMouse:(NSEvent*)e { return YES; }   // the test app is never active
- (BOOL)isFlipped { return YES; }
- (void)keyDown:(NSEvent*)e { ++keyDowns; lastChars = [[e characters] UTF8String] ?: ""; }
- (void)keyUp:(NSEvent*)e { ++keyUps; }
- (void)flagsChanged:(NSEvent*)e {}
- (void)mouseDown:(NSEvent*)e { [[self window] makeFirstResponder:self]; }
@end

/* The test window. The test app is never active, so its window is never key, and WebKit passes plain mouse moves to
 * the page only in an active window: asKey makes the window say it is key, as a host's window is while the user works
 * in it (WebKit learns it from the key-window notifications, set_as_key posts them). */
@interface MapUITestWindow : NSWindow {
@public
    BOOL asKey;
}
@end
@implementation MapUITestWindow
- (BOOL)isKeyWindow { return asKey || [super isKeyWindow]; }
@end
void set_as_key(NSWindow* w, bool on) {
    if (![w isKindOfClass:[MapUITestWindow class]]) return;
    ((MapUITestWindow*)w)->asKey = on;
    [[NSNotificationCenter defaultCenter] postNotificationName:on ? NSWindowDidBecomeKeyNotification
                                                                   : NSWindowDidResignKeyNotification object:w];
}

namespace {

int g_fail = 0;
// the page's controls: the user view's Drive knob, the Power (Bypass) button in the header, and in the dev view the
// listening slot's 6AS6 Bias knob and slot A's notes field (the page's text input)
const char* kDriveSel = "#u-drive .kbody";
const char* kBypassSel = "#power";
const char* kFocusKnobSel = "#a-bias6 .kbody";
const char* kTextSel = "#notes-a";
int g_cycles = 20;
bool g_quick = false;                                   // --quick: focus mode 3 only (the default; 0-2 are the baseline record)
double elapsed() {
    static const NSTimeInterval t0 = [NSDate timeIntervalSinceReferenceDate];
    return [NSDate timeIntervalSinceReferenceDate] - t0;
}
void check(bool ok, const char* what) {
    if (getenv("MAP_UI_TEST_TIMES")) std::printf("%7.1f s", elapsed());
    std::printf("  %s  %s\n", ok ? "pass" : "FAIL", what);
    if (!ok) ++g_fail;
}
std::string fmt_d(const char* f, double v) {
    char b[160];
    std::snprintf(b, sizeof b, f, v);
    return b;
}
void check(bool ok, const char* what, const std::string& detail) {
    std::printf("  %s  %s%s%s\n", ok ? "pass" : "FAIL", what, detail.empty() ? "" : ": ", detail.c_str());
    if (!ok) ++g_fail;
}
void note(bool ok, const char* what) { std::printf("  %s  %s\n", ok ? "yes " : "no  ", what); }

void spin(double s) { [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:s]]; }

bool wait_for(const std::function<bool()>& f, double timeout = 3.0) {
    NSDate* end = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while ([end timeIntervalSinceNow] > 0) {
        if (f()) return true;
        spin(0.02);
    }
    return f();
}

WKWebView* find_webview(NSView* v) {
    if ([v isKindOfClass:[WKWebView class]]) return (WKWebView*)v;
    for (NSView* s in [v subviews])
        if (WKWebView* w = find_webview(s)) return w;
    return nil;
}

std::string js(WKWebView* wk, const std::string& code) {
    // shared state on the heap: the completion block may outlive a timed-out wait (a __block variable moves to the
    // heap when WebKit copies the block, so a pointer taken to it beforehand would go stale)
    struct Result { bool done = false; std::string out; };
    auto r = std::make_shared<Result>();
    [wk evaluateJavaScript:[NSString stringWithUTF8String:code.c_str()]
         completionHandler:^(id v, NSError* err) {
             if (err) r->out = std::string("ERR ") + [[err description] UTF8String];
             else if (v) r->out = [[NSString stringWithFormat:@"%@", v] UTF8String];
             r->done = true;
         }];
    wait_for([&] { return r->done; });
    return r->out;
}

double resident_mb() {
    mach_task_basic_info info{};
    mach_msg_type_number_t n = MACH_TASK_BASIC_INFO_COUNT;
    task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &n);
    return double(info.resident_size) / (1024.0 * 1024.0);
}

NSTimeInterval g_t = 1000.0;
NSInteger g_evn = 1;

/* The "hardware" left button. Synthetic NSEvents leave the real button state alone, so +[NSEvent pressedMouseButtons],
 * which the editor and WebKit read (WebKit for PointerEvent.buttons), answers from here instead: down on every press
 * the test sends, up on every release it sends, and up through hardware_up() for a release that no event reports. */
unsigned g_buttons = 0;
NSUInteger test_pressed_buttons(id, SEL) { return g_buttons; }
void install_test_buttons() {
    method_setImplementation(class_getClassMethod([NSEvent class], @selector(pressedMouseButtons)),
                             (IMP)test_pressed_buttons);
}
void track_buttons(NSEventType type) {
    if (type == NSEventTypeLeftMouseDown) g_buttons |= 1u;
    else if (type == NSEventTypeLeftMouseUp) g_buttons &= ~1u;
}
void hardware_up() { g_buttons &= ~1u; }               // the button is released; no event says so

// centre of a page element, in window coordinates
NSPoint element_point(WKWebView* wk, const char* selector) {
    const std::string r = js(wk, std::string("(() => { const b = document.querySelector('") + selector +
                                     "').getBoundingClientRect(); return (b.left + b.width / 2) + ',' + "
                                     "(b.top + b.height / 2); })()");
    double x = 0, y = 0;
    std::sscanf(r.c_str(), "%lf,%lf", &x, &y);
    NSPoint p = NSMakePoint(x, [wk isFlipped] ? y : [wk bounds].size.height - y);
    return [wk convertPoint:p toView:nil];
}

void mouse(NSWindow* w, NSEventType type, NSPoint p) {
    track_buttons(type);
    NSEvent* e = [NSEvent mouseEventWithType:type location:p modifierFlags:0 timestamp:(g_t += 0.05)
                                windowNumber:[w windowNumber] context:nil eventNumber:g_evn++ clickCount:1
                                    pressure:type == NSEventTypeLeftMouseUp ? 0.0f : 1.0f];
    [w sendEvent:e];
}
void click(NSWindow* w, NSPoint p) {
    mouse(w, NSEventTypeLeftMouseDown, p);
    spin(0.05);
    mouse(w, NSEventTypeLeftMouseUp, p);
    spin(0.25);
}
void drag(NSWindow* w, NSPoint from, double dy_up) {
    mouse(w, NSEventTypeLeftMouseDown, from);
    spin(0.05);
    for (int i = 1; i <= 10; ++i) {
        // window coordinates are y-up
        mouse(w, NSEventTypeLeftMouseDragged, NSMakePoint(from.x, from.y + dy_up * i / 10.0));
        spin(0.03);
    }
    mouse(w, NSEventTypeLeftMouseUp, NSMakePoint(from.x, from.y + dy_up));
    spin(0.3);
}

void hdrag(NSWindow* w, NSPoint from, double dx) {
    mouse(w, NSEventTypeLeftMouseDown, from);
    spin(0.05);
    for (int i = 1; i <= 10; ++i) {
        mouse(w, NSEventTypeLeftMouseDragged, NSMakePoint(from.x + dx * i / 10.0, from.y));
        spin(0.03);
    }
    mouse(w, NSEventTypeLeftMouseUp, NSMakePoint(from.x + dx, from.y));
    spin(0.3);
}

NSEvent* key_event(NSWindow* w, NSEventType type, NSString* chars, unsigned short code, NSEventModifierFlags mods = 0) {
    return [NSEvent keyEventWithType:type location:NSZeroPoint modifierFlags:mods timestamp:(g_t += 0.02)
                        windowNumber:[w windowNumber] context:nil characters:chars charactersIgnoringModifiers:chars
                           isARepeat:NO keyCode:code];
}
void key(NSWindow* w, NSString* chars, unsigned short code) {
    [w sendEvent:key_event(w, NSEventTypeKeyDown, chars, code)];
    spin(0.03);
    [w sendEvent:key_event(w, NSEventTypeKeyUp, chars, code)];
    spin(0.05);
}
NSString* str(unichar c) { return [NSString stringWithCharacters:&c length:1]; }

// ---- host-side edit log (both formats) -----------------------------------------------------------------------
// what the host saw from the editor: begin / perform / end per parameter id, in order
struct Ev {
    char type;      // 'b' begin, 'p' perform (value change), 'e' end
    int id;
    double v;
};
struct Probe {
    std::vector<Ev> log;
    std::function<double(int)> norm;            // the host's current normalized value of a parameter
    std::function<void(int, double)> set_norm;  // the host sets a value (an undo step)
    // the host's undo history: one entry per closed gesture (id, value before, value after)
    struct Step { int id; double before, after; };
    std::vector<Step> undo;
    std::vector<std::pair<int, double>> open;   // gestures begun and not yet ended: id, value before
    // the last value the host knows for each id (from performs). Notifications may arrive after the value has already
    // changed (AU listeners run later on the run loop), so a gesture's "before" comes from here, not from norm().
    std::map<int, double> known;
    void reset(std::initializer_list<int> ids) {
        log.clear();
        undo.clear();
        open.clear();
        known.clear();
        for (int id : ids) known[id] = norm(id);
    }
    double value(int id) { return known.count(id) ? known[id] : norm(id); }
    void begin(int id) { log.push_back({'b', id, 0}); open.push_back({id, value(id)}); }
    void perform(int id, double v) { log.push_back({'p', id, v}); known[id] = v; }
    void end(int id) {
        log.push_back({'e', id, 0});
        for (auto it = open.begin(); it != open.end(); ++it)
            if (it->first == id) { undo.push_back({id, it->second, value(id)}); open.erase(it); break; }
    }
};

/* Gesture invariants: every perform is inside an open gesture on the same id; gestures do not nest or interleave
 * (one control at a time); every begin has exactly one end on the same id; nothing is left open. Returns "" if they
 * hold, else the first violation. */
std::string gesture_violation(const std::vector<Ev>& log) {
    int open = -1;
    char buf[160];
    for (std::size_t i = 0; i < log.size(); ++i) {
        const Ev& e = log[i];
        if (e.type == 'b') {
            if (open >= 0) { std::snprintf(buf, sizeof buf, "begin(%d) while %d is open (event %zu)", e.id, open, i); return buf; }
            open = e.id;
        } else if (e.type == 'p') {
            if (open != e.id) { std::snprintf(buf, sizeof buf, "perform(%d) outside its gesture (open %d, event %zu)", e.id, open, i); return buf; }
        } else {
            if (open != e.id) { std::snprintf(buf, sizeof buf, "end(%d) without its begin (open %d, event %zu)", e.id, open, i); return buf; }
            open = -1;
        }
    }
    if (open >= 0) { std::snprintf(buf, sizeof buf, "gesture on %d never ended", open); return buf; }
    return "";
}

/* Begin / end pairing only. For checks where the host itself changes a value mid-test: an AU listener reports the
 * host's own AUParameterSet as a value change too (it cannot tell senders apart), so performs are not judged here;
 * the value checks show whether the editor moved anything. */
std::string pairing_violation(const std::vector<Ev>& log) {
    std::vector<Ev> be;
    for (const Ev& e : log) if (e.type != 'p') be.push_back(e);
    return gesture_violation(be);
}

void mouse_moved(NSWindow* w, NSPoint p) {
    NSEvent* e = [NSEvent mouseEventWithType:NSEventTypeMouseMoved location:p modifierFlags:0 timestamp:(g_t += 0.02)
                                windowNumber:[w windowNumber] context:nil eventNumber:g_evn++ clickCount:0 pressure:0];
    [w sendEvent:e];
}
/* A plain mouse move, handed over the way AppKit hands it out: to the owner of each mouse-moved tracking area on the
 * web view other than the view itself, i.e. WebKit's own (whose owner is a WebKit object, so none of the editor's
 * web-view methods sees the move) and the editor's (its plain-move watch), else WebKit's own -[WKWebView mouseMoved:].
 * AppKit's order among the areas is not documented, so the order is the test's: */
enum class Areas { kAll, kWebKitFirst, kEditorFirst, kWebKitOnly };
const char* webkit_mouse_moved(NSWindow* w, WKWebView* wk, NSPoint p, Areas order = Areas::kAll) {
    NSEvent* e = [NSEvent mouseEventWithType:NSEventTypeMouseMoved location:p modifierFlags:0 timestamp:(g_t += 0.02)
                                windowNumber:[w windowNumber] context:nil eventNumber:g_evn++ clickCount:0 pressure:0];
    std::vector<id> webkit, editor, all;
    for (NSTrackingArea* a in [wk trackingAreas]) {
        id owner = [a owner];
        if (owner != wk && ([a options] & NSTrackingMouseMoved) && [owner respondsToSelector:@selector(mouseMoved:)]) {
            (std::string(object_getClassName(owner)).rfind("GyreMove", 0) == 0 ? editor : webkit).push_back(owner);
            all.push_back(owner);
        }
    }
    std::vector<id> to = order == Areas::kAll ? all : order == Areas::kWebKitOnly ? webkit : std::vector<id>{};
    if (order == Areas::kWebKitFirst || order == Areas::kEditorFirst) {
        const auto& first = order == Areas::kWebKitFirst ? webkit : editor;
        const auto& second = order == Areas::kWebKitFirst ? editor : webkit;
        to.insert(to.end(), first.begin(), first.end());
        to.insert(to.end(), second.begin(), second.end());
    }
    for (id o : to) [o mouseMoved:e];
    if (!to.empty()) return "tracking areas";
    ((void (*)(id, SEL, NSEvent*))class_getMethodImplementation([WKWebView class], @selector(mouseMoved:)))(
        wk, @selector(mouseMoved:), e);
    return "WKWebView";
}

/* The editor's log lines (subsystem local.map.gyre) since `since`, read back from the unified log, as a Live 12 run's
 * capture would read them. Empty if the store cannot be opened (or before macOS 12). */
std::vector<std::string> gyre_log_since(NSDate* since) {
    std::vector<std::string> out;
    if (@available(macOS 12.0, *)) @autoreleasepool {
        NSError* err = nil;
        OSLogStore* store = [OSLogStore storeWithScope:OSLogStoreCurrentProcessIdentifier error:&err];
        if (!store) return out;
        OSLogPosition* pos = [store positionWithDate:since];
        NSPredicate* pred = [NSPredicate predicateWithFormat:@"subsystem == %@", @"local.map.gyre"];
        OSLogEnumerator* en = [store entriesEnumeratorWithOptions:0 position:pos predicate:pred error:&err];
        for (OSLogEntry* entry in en)
            if ([entry.date compare:since] != NSOrderedAscending) out.push_back([[entry composedMessage] UTF8String] ?: "");
    }
    return out;
}

/* The #105 Bypass -> Drive bug (Live 12, VST 3: a Bypass click after a knob drag set Drive to 0, and undo did not
 * restore it). Drag Drive, move to Bypass, click it, in three ways:
 *   normal      the mouse-up of the drag reaches the web view
 *   inactive    the window is not key when the drag starts (another window is)
 *   lost-up     the web view never sees the drag's mouse-up (a host that eats it), then the mouse moves to Bypass
 * After each: Drive unchanged since the drag ended, Bypass toggled, only Bypass's id edited by the click, the gesture
 * invariants hold, and undoing the two gestures restores Drive and Bypass. Returns the number of failures. */
int bypass_drive_checks(NSWindow* win, WKWebView* wk, Probe& probe, int mode, const char* knob, const char* bypass,
                        int drive_id, int bypass_id) {
    js(wk, "gyre_focusMode(" + std::to_string(mode) + ")");
    spin(0.1);
    [win setAcceptsMouseMovedEvents:YES];
    int fails = 0;
    for (const char* variant : {"normal", "inactive", "lost-up"}) {
        const std::string v = variant;
        NSWindow* other = nil;
        if (v == "inactive") {
            other = [[NSWindow alloc] initWithContentRect:NSMakeRect(60, 60, 200, 100) styleMask:NSWindowStyleMaskTitled
                                                  backing:NSBackingStoreBuffered defer:NO];
            [other setReleasedWhenClosed:NO];
            [other orderFrontRegardless];
            [other makeKeyWindow];
            spin(0.1);
        }
        probe.set_norm(drive_id, 0.3);              // a known start: Drive 2.4x, room to rise and to fall
        probe.set_norm(bypass_id, 0.0);
        spin(0.3);
        probe.reset({drive_id, bypass_id});
        const double d0 = probe.norm(drive_id), b0 = probe.norm(bypass_id);
        const NSPoint k = element_point(wk, knob), b = element_point(wk, bypass);
        const bool dbg = getenv("MAP_UI_TEST_DEBUG") != nullptr;
        if (dbg)
            js(wk, "window.__mm = []; if (!window.__mmOn) { window.__mmOn = 1; for (const t of ['pointermove','mousemove']) "
                   "document.addEventListener(t, e => __mm.push(t[0] + ':' + e.which + '/' + e.button + '/' + e.buttons + '/' + "
                   "(e.pressure === undefined ? '-' : e.pressure)), true); } 0");
        mouse(win, NSEventTypeLeftMouseDown, k);
        spin(0.05);
        for (int i = 1; i <= 10; ++i) {
            mouse(win, NSEventTypeLeftMouseDragged, NSMakePoint(k.x, k.y + 3.0 * i));   // up: Drive rises
            spin(0.03);
        }
        if (v != "lost-up") mouse(win, NSEventTypeLeftMouseUp, NSMakePoint(k.x, k.y + 30));
        spin(0.3);
        const double d1 = probe.norm(drive_id);
        // the pointer travels down to the Bypass button (button up), then clicks it
        for (int i = 1; i <= 10; ++i) {
            mouse_moved(win, NSMakePoint(k.x + (b.x - k.x) * i / 10.0, k.y + 30 + (b.y - k.y - 30) * i / 10.0));
            spin(0.02);
        }
        if (dbg) std::printf("  debug [%s] events: %s\n", variant, js(wk, "__mm.join(' ')").c_str());
        click(win, b);
        spin(0.4);
        const double d2 = probe.norm(drive_id), b2 = probe.norm(bypass_id);
        bool only_bypass = true;    // after the drag's last Drive event, the host saw edits on Bypass only
        std::size_t last_drive = 0;
        for (std::size_t i = 0; i < probe.log.size(); ++i)
            if (probe.log[i].id == drive_id) last_drive = i;
        bool seen_bypass = false;
        for (std::size_t i = 0; i < probe.log.size(); ++i) {
            if (probe.log[i].id == bypass_id) seen_bypass = true;
            if (seen_bypass && probe.log[i].id != bypass_id && !(probe.log[i].type == 'e' && i <= last_drive))
                only_bypass = false;
        }
        const std::string viol = gesture_violation(probe.log);
        // undo the steps the host recorded, newest first
        for (auto it = probe.undo.rbegin(); it != probe.undo.rend(); ++it) probe.set_norm(it->id, it->before);
        spin(0.2);
        const double d3 = probe.norm(drive_id), b3 = probe.norm(bypass_id);
        char buf[400];
        auto report = [&](bool ok, const std::string& what) {
            std::snprintf(buf, sizeof buf, "[mode %d, %s] %s", mode, variant, what.c_str());
            check(ok, buf);
            fails += !ok;
        };
        std::snprintf(buf, sizeof buf, "Drive unchanged by the Bypass click (after drag %.4f, after click %.4f)", d1, d2);
        report(d1 > d0 && d2 == d1, buf);
        report((b2 >= 0.5) != (b0 >= 0.5), "Bypass toggled");
        report(only_bypass && seen_bypass, "the click edited Bypass's id only");
        report(viol.empty(), "every beginEdit has one endEdit on the same id, no interleaving" +
                                 (viol.empty() ? std::string() : " (" + viol + ")"));
        std::snprintf(buf, sizeof buf, "undo of the recorded gestures restores Drive and Bypass (%.4f / %.4f, want %.4f / %.4f)",
                      d3, b3, d0, b0);
        report(std::abs(d3 - d0) < 1e-9 && (b3 >= 0.5) == (b0 >= 0.5), buf);
        if (other) {
            [other orderOut:nil];
            [other close];
            [other release];
            [win makeKeyWindow];
        }
        // leave Bypass off for the next variant
        if (probe.norm(bypass_id) >= 0.5) probe.set_norm(bypass_id, 0.0);
        spin(0.2);
    }
    return fails;
}

// ---- focus checks, one mode --------------------------------------------------------------------------------------
// returns the number of failed checks for this mode
int focus_checks(NSWindow* win, MapUITestHostView* hostv, WKWebView* wk, int mode) {
    std::printf(" focus mode %d\n", mode);
    js(wk, "gyre_focusMode(" + std::to_string(mode) + ")");
    js(wk, std::string("(e => { e.value = ''; e.dispatchEvent(new Event('input')); })(document.querySelector('") + kTextSel + "'))");
    spin(0.1);
    [win makeFirstResponder:hostv];
    int fails = 0;
    auto expect = [&](bool ok, const char* what) {
        // mode 3 is the shipped default: its checks must pass. Lower modes are the baseline record.
        if (mode == 3) check(ok, what);
        else note(ok, what);
        fails += !ok;
    };

    // 1. click (and drag) a control, then the space bar
    drag(win, element_point(wk, kFocusKnobSel), 20);
    const bool wv_first = [win firstResponder] == wk;
    if (mode >= 2) expect(!wv_first, "web view did not become first responder on a knob drag");
    else note(wv_first, "web view became first responder on a knob drag");
    const int kd0 = hostv->keyDowns, ku0 = hostv->keyUps;
    key(win, @" ", 49);
    spin(0.3);   // WebKit's asynchronous re-dispatch of an unhandled key, if any
    expect(hostv->keyDowns == kd0 + 1 && hostv->keyUps == ku0 + 1,
           "space bar after a knob drag reached the host view (key down and key up)");
    key(win, @"a", 0);   // a computer-keyboard MIDI key in most hosts
    spin(0.3);
    expect(hostv->keyDowns == kd0 + 2 && hostv->keyUps == ku0 + 2, "letter key (MIDI keyboard) reached the host view");
    click(win, element_point(wk, kBypassSel));
    click(win, element_point(wk, kBypassSel));
    const int kd1 = hostv->keyDowns;
    key(win, @" ", 49);
    spin(0.3);
    expect(hostv->keyDowns == kd1 + 1, "space bar after clicking a button reached the host view");
    const std::string pressed = js(wk, "gyre.param(4) >= 0.5 ? 'on' : 'off'");
    expect(pressed == "off", "space bar did not press the page's button");
    NSEvent* cmdz = key_event(win, NSEventTypeKeyDown, @"z", 6, NSEventModifierFlagCommand);
    expect(![win performKeyEquivalent:cmdz], "Cmd-Z not claimed by the web view (left to the host's menus)");

    // 2. the text field
    click(win, element_point(wk, kTextSel));
    spin(0.2);
    expect([win firstResponder] == wk, "clicking the text field gave the web view key focus");
    key(win, @"a", 0);
    key(win, @"b", 11);
    key(win, str(NSLeftArrowFunctionKey), 123);
    key(win, @"X", 7);
    spin(0.2);
    const std::string v = js(wk, std::string("document.querySelector('") + kTextSel + "').value");
    expect(v == "aXb", ("typing and the left arrow edit the text field (got \"" + v + "\")").c_str());
    const int kd2 = hostv->keyDowns;
    key(win, @" ", 49);
    spin(0.2);
    expect(hostv->keyDowns == kd2, "space bar typed into the field went to the page, not the host");
    NSEvent* cmda = key_event(win, NSEventTypeKeyDown, @"a", 0, NSEventModifierFlagCommand);
    expect([win performKeyEquivalent:cmda], "Cmd-A in the text field is handled by the page (clipboard keys)");
    spin(0.1);
    // Esc: blur, and the host gets its keys back
    key(win, str(27), 53);
    spin(0.3);
    expect([win firstResponder] == hostv, "Esc in the text field handed first responder back to the host view");
    const int kd3 = hostv->keyDowns;
    key(win, @" ", 49);
    spin(0.3);
    expect(hostv->keyDowns == kd3 + 1, "space bar after Esc reached the host view");
    // click elsewhere in the page
    click(win, element_point(wk, kTextSel));
    click(win, element_point(wk, kFocusKnobSel));
    spin(0.3);
    expect([win firstResponder] != wk || mode < 2, "a click on the knob after the field took key focus back");
    const int kd4 = hostv->keyDowns;
    key(win, @" ", 49);
    spin(0.3);
    expect(hostv->keyDowns == kd4 + 1, "space bar after clicking away from the field reached the host view");
    // click on the host outside the editor
    click(win, element_point(wk, kTextSel));
    click(win, NSMakePoint(1650, 40));    // window coordinates (y up): the host area outside the editor
    spin(0.3);
    const std::string active = js(wk, "document.activeElement ? document.activeElement.id : ''");
    if (getenv("MAP_UI_TEST_DEBUG"))
        std::printf("  debug first responder %s, active element \"%s\"\n",
                    [NSStringFromClass([[win firstResponder] class]) UTF8String], active.c_str());
    expect([win firstResponder] == hostv && active != std::string(kTextSel).substr(1),
           "a click on the host outside the editor blurred the field and gave the host its keys");
    return fails;
}

// ---- the window -------------------------------------------------------------------------------------------------
struct Window {
    NSWindow* win = nil;
    MapUITestHostView* host = nil;
    Window() {
        // larger than the editor, so the test can click the host outside it
        win = [[MapUITestWindow alloc] initWithContentRect:NSMakeRect(40, 40, 1700, 900)
                                          styleMask:NSWindowStyleMaskTitled
                                            backing:NSBackingStoreBuffered defer:NO];
        [win setReleasedWhenClosed:NO];
        host = [[MapUITestHostView alloc] initWithFrame:NSMakeRect(0, 0, 1700, 900)];
        [win setContentView:host];
        [win orderFrontRegardless];   // visible, without activating the app
        [win makeKeyWindow];
        [win makeFirstResponder:host];
    }
    ~Window() {
        [win orderOut:nil];
        [win close];
        [host release];
        [win release];
    }
};

// ---- checks both formats share -----------------------------------------------------------------------------------
void show_view(WKWebView* wk, const char* view);
void click_sel(NSWindow* win, WKWebView* wk, const std::string& sel) { click(win, element_point(wk, sel.c_str())); }


NSEvent* mouse_event(NSWindow* w, NSEventType type, NSPoint p) {          // sent at once by the caller
    track_buttons(type);
    return [NSEvent mouseEventWithType:type location:p modifierFlags:0 timestamp:(g_t += 0.05)
                          windowNumber:[w windowNumber] context:nil eventNumber:g_evn++ clickCount:1
                              pressure:type == NSEventTypeLeftMouseUp ? 0.0f : 1.0f];
}
std::string drive_text(WKWebView* wk) { return js(wk, "document.getElementById('u-drive-val').textContent"); }
std::string norm_text(double n) {                         // the page's Drive readout for a normalized value
    char b[32];
    std::snprintf(b, sizeof b, "%.2f×", mapvs::to_plain(mapvs::kDriveRange, n));
    return b;
}

/* #105 Live 12 smoke, P3 and P4 (Drive jumping to 8.00; the page not following an undo). Both formats. */
void smoke_p3_p4_checks(Window& w, WKWebView* wk, Probe& probe) {
    using namespace mapvs;
    show_view(wk, "user");
    constexpr double kTol = 1e-6;
    auto host_view = [&] { [w.win makeFirstResponder:w.host]; };
    char buf[300];

    // P4, drag variant: drag Drive, Space x2, Tab x2 (to the host), then the host undoes the drag; the page must show
    // the undone value, and a press far away (the host's menu bar, here the host's area) must not move Drive
    probe.set_norm(kDrive, 0.125);                      // 1.00x
    probe.set_norm(kBypass, 0.0);
    spin(0.3);
    probe.reset({kDrive, kBypass});
    host_view();
    drag(w.win, element_point(wk, kDriveSel), 50);
    const double dragged = probe.norm(kDrive);
    for (int k = 0; k < 2; ++k) key(w.win, @" ", 49);
    for (int k = 0; k < 2; ++k) key(w.win, @"\t", 48);
    for (auto it = probe.undo.rbegin(); it != probe.undo.rend(); ++it) probe.set_norm(it->id, it->before);   // Cmd-Z
    const bool shown = wait_for([&] { return drive_text(wk) == norm_text(0.125); }, 1.5);
    click(w.win, NSMakePoint(1650, 40));                // a press outside the editor
    spin(0.3);
    std::snprintf(buf, sizeof buf, "P4 (drag, Space x2, Tab x2, host undo): the page shows the undone Drive (%s, got %s) "
                                   "and a later press elsewhere leaves it (host %.4f)", norm_text(0.125).c_str(),
                  drive_text(wk).c_str(), probe.norm(kDrive));
    check(dragged > 0.2 && shown && std::abs(probe.norm(kDrive) - 0.125) < kTol && drive_text(wk) == norm_text(0.125), buf);

    // the same with the drag's mouse-up lost (never reaches the web view; the host routes it elsewhere in its app).
    // Timed so that the release arrives well inside the 250 ms hardware fallback, and checked right before and right
    // after it: the app-wide monitor, not the fallback, is what ends the drag here (PR #149 review round 3).
    NSWindow* other = [[NSWindow alloc] initWithContentRect:NSMakeRect(60, 60, 200, 100) styleMask:NSWindowStyleMaskTitled
                                                    backing:NSBackingStoreBuffered defer:NO];
    [other setReleasedWhenClosed:NO];
    [other orderFrontRegardless];
    [w.win makeKeyWindow];
    probe.reset({kDrive, kBypass});
    const NSPoint k = element_point(wk, kDriveSel);
    mouse(w.win, NSEventTypeLeftMouseDown, k);
    spin(0.05);
    for (int i = 1; i <= 10; ++i) {
        mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(k.x, k.y + 5.0 * i));
        spin(0.03);
    }
    const double t_last = elapsed();                    // the last mouse event the web view got
    spin(0.03);
    const double mid = probe.norm(kDrive);              // the drag moved Drive
    probe.set_norm(kDrive, 0.125);                      // the host undoes while the page still thinks it drags
    const bool open_before = js(wk, "String(gyre.dragging())") == "true";
    // the release, dispatched by the app to another of its windows (-[NSApplication sendEvent:], where a host's events
    // go and where local monitors run)
    [NSApp sendEvent:mouse_event(other, NSEventTypeLeftMouseUp, NSMakePoint(20, 20))];
    const bool open_after = js(wk, "String(gyre.dragging())") == "true";
    const double t_after = elapsed() - t_last;
    std::snprintf(buf, sizeof buf, "a release routed elsewhere in the app ends the drag through the app-wide monitor "
                                   "(open just before: %s, after: %s, %.0f ms after the last mouse event, under the 250 ms "
                                   "hardware fallback)", open_before ? "yes" : "no", open_after ? "yes" : "no",
                  t_after * 1000.0);
    check(open_before && !open_after && t_after < 0.25, buf);
    spin(0.2);
    const bool ended = wait_for([&] { return js(wk, "String(gyre.state && gyre.param(0))") != "" &&
                                             drive_text(wk) == norm_text(0.125); }, 1.5);
    // then the pointer goes far up (the menu bar) and presses there, then back to Power: nothing moves Drive
    mouse_moved(w.win, NSMakePoint(k.x, k.y + 400));
    click(w.win, NSMakePoint(1650, 40));
    click(w.win, element_point(wk, kBypassSel));
    spin(0.3);
    std::snprintf(buf, sizeof buf, "lost mouse-up, released elsewhere in the app, host undo meanwhile: the drag ends at the "
                                   "release, the page shows the host's value, later presses do not move Drive (host %.4f, "
                                   "page %s, mid-drag %.4f)", probe.norm(kDrive), drive_text(wk).c_str(), mid);
    check(mid > 0.15 && ended && std::abs(probe.norm(kDrive) - 0.125) < kTol && drive_text(wk) == norm_text(0.125) &&
              probe.norm(kBypass) >= 0.5 && pairing_violation(probe.log).empty(), buf, pairing_violation(probe.log));
    [other close];
    [other release];
    probe.set_norm(kBypass, 0.0);
    spin(0.2);

    // the release lost everywhere (no event at all): the hardware button state ends the drag within ~0.3 s; a host
    // change after that is shown, and the pointer travelling far up then pressing does not move Drive
    probe.reset({kDrive, kBypass});
    {
        const NSPoint kk = element_point(wk, kDriveSel);
        mouse(w.win, NSEventTypeLeftMouseDown, kk);
        spin(0.05);
        for (int i = 1; i <= 6; ++i) {
            mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kk.x, kk.y + 5.0 * i));
            spin(0.03);
        }
        hardware_up();                                  // released: no event at all
        spin(0.6);                                      // no release anywhere; the hardware button is up
        probe.set_norm(kDrive, 0.25);                   // the host changes Drive (an undo, automation)
        const bool follows = wait_for([&] { return drive_text(wk) == norm_text(0.25); }, 1.5);
        mouse_moved(w.win, NSMakePoint(kk.x, kk.y + 400));
        click(w.win, NSMakePoint(1650, 40));
        spin(0.3);
        std::snprintf(buf, sizeof buf, "release lost everywhere: the drag ends on the hardware button state, the page then "
                                       "follows the host (%s), a far press leaves Drive (host %.4f)", drive_text(wk).c_str(),
                      probe.norm(kDrive));
        check(follows && std::abs(probe.norm(kDrive) - 0.25) < kTol && pairing_violation(probe.log).empty(), buf,
              pairing_violation(probe.log));
    }

    // Live 12 VST 3 P4 (28 Dec): a drag whose release reaches nothing, and then no mouse event at all (keys only: Space,
    // Tab, Cmd-Z). With the button really up, the press ends on the hardware state alone: its gesture closes within a
    // bounded time with no further mouse event, so the host's undo of the drag applies and is shown. A button held
    // still (the hardware says down, nothing moves) keeps the drag: no gesture end, and the next move goes on with it.
    {
        probe.set_norm(kDrive, 0.5);
        probe.set_norm(kBypass, 0.0);
        spin(0.3);
        probe.reset({kDrive});
        const NSPoint kd = element_point(wk, kDriveSel);
        mouse(w.win, NSEventTypeLeftMouseDown, kd);
        spin(0.05);
        for (int i = 1; i <= 3; ++i) {
            mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + 12.0 * i));
            spin(0.05);
        }
        const double dragged = probe.norm(kDrive);
        hardware_up();                                  // released; no event says so, and none follows
        const double t0 = elapsed();
        double t_end = -1.0;
        wait_for([&] {
            for (const Ev& x : probe.log)
                if (x.type == 'e' && x.id == kDrive) { t_end = elapsed() - t0; return true; }
            return false;
        }, 2.0);
        for (auto it = probe.undo.rbegin(); it != probe.undo.rend(); ++it) probe.set_norm(it->id, it->before);   // Cmd-Z
        const bool undone = wait_for([&] { return drive_text(wk) == norm_text(0.5); }, 1.5) &&
                            std::abs(probe.norm(kDrive) - 0.5) < kTol;
        char buf2[300];
        std::snprintf(buf2, sizeof buf2, "P4: release lost, then no mouse event: the drag's gesture ends on the hardware "
                                         "state in %.0f ms (bound 500), the host's undo restores Drive and the page shows it "
                                         "(dragged %.4f, after undo %s)", t_end * 1000.0, dragged, drive_text(wk).c_str());
        check(dragged > 0.5 + 0.01 && t_end >= 0.0 && t_end <= 0.5 && probe.undo.size() == 1 && undone &&
                  pairing_violation(probe.log).empty(), buf2, pairing_violation(probe.log));

        // held still: hardware down, nothing moves for 1.5 s (six fallback windows), then the drag goes on
        probe.set_norm(kDrive, 0.5);
        spin(0.3);
        probe.reset({kDrive});
        mouse(w.win, NSEventTypeLeftMouseDown, kd);
        spin(0.05);
        mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + 12.0));
        spin(1.5);
        bool ended = false;
        for (const Ev& x : probe.log) ended = ended || (x.type == 'e' && x.id == kDrive);
        const bool still = js(wk, "String(gyre.dragging())") == "true";
        const double mid = probe.norm(kDrive);
        mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + 36.0));
        spin(0.1);
        const double later = probe.norm(kDrive);
        mouse(w.win, NSEventTypeLeftMouseUp, NSMakePoint(kd.x, kd.y + 36.0));
        spin(0.2);
        int ends = 0;
        for (const Ev& x : probe.log) ends += x.type == 'e' && x.id == kDrive;
        std::snprintf(buf2, sizeof buf2, "P4: a button held still for 1.5 s keeps the drag (no gesture end, still dragging %s), "
                                         "the next move goes on (Drive %.4f -> %.4f), the release ends it once",
                      still ? "yes" : "no", mid, later);
        check(!ended && still && later > mid + 0.01 && ends == 1 && pairing_violation(probe.log).empty(), buf2,
              pairing_violation(probe.log));
        spin(0.2);
    }

    // Live 12 VST 3 P3: the release reaches nothing (no event anywhere), then the pointer goes to Power, then the
    // Power click. Five cycles as in the runs (+/-36 pt in 12 pt steps). Drive must keep its dragged value through the
    // move and the click. How the move reaches the editor:
    //   dragged       Live goes on delivering mouse-dragged events to the web view (the 0e81f1e run, most cycles)
    //   moved         Live hands the move to WebKit as a plain mouse move, at once, before the editor's timer can see
    //                 the button is up (the 0e81f1e run's failing cycles)
    //   latched       the same, but the hardware state still says the button is down, for seconds (the b4f2cd6
    //                 trace, 26 Dec: pressedMouseButtons, the CG HID and session states, PointerEvent.buttons all 1)
    //                 served to WebKit's tracking area first, to the editor's first, or to WebKit's only
    //   + release point  the drag ends with a dragged event that moves nothing (the automation's move to the release
    //                 point), still latched, so it is announced to the page: the 3b27bbe AU run (27 Dec), where that
    //                 announcement was left over and let the plain move through, WebKit's area served first
    //   + stale       one more announcement the page cannot tell from a real one, just before the move: the page's
    //                 own check is beaten, so only the native side (edits of a press it has ended are void) holds
    // each on the pointer's way up to Power (10 steps) or as one event at Power's place (a warp).
    enum Tail { kNone, kReleasePoint, kStale };
    struct Variant { const char* name; bool as_drag, steps, hw_up; Areas areas; Tail tail; };
    const Variant variants[] = {
        {"dragged, moves", true, true, true, Areas::kAll, kNone},
        {"dragged, warp", true, false, true, Areas::kAll, kNone},
        {"moved, moves", false, true, true, Areas::kAll, kNone},
        {"moved, warp", false, false, true, Areas::kAll, kNone},
        {"latched, WebKit's area first, moves", false, true, false, Areas::kWebKitFirst, kNone},
        {"latched, WebKit's area first, warp", false, false, false, Areas::kWebKitFirst, kNone},
        {"latched, the editor's area first, warp", false, false, false, Areas::kEditorFirst, kNone},
        {"latched, WebKit's area only, warp", false, false, false, Areas::kWebKitOnly, kNone},
        {"latched + release point, WebKit's area first, warp", false, false, false, Areas::kWebKitFirst, kReleasePoint},
        {"latched + release point, WebKit's area first, moves", false, true, false, Areas::kWebKitFirst, kReleasePoint},
        {"latched + stale, WebKit's area first, warp", false, false, false, Areas::kWebKitFirst, kStale},
    };
    const char* moved_path = "";
    for (const Variant& v : variants) {
        const char* variant = v.name;
        const bool as_drag = v.as_drag, steps = v.steps;
        set_as_key(w.win, !as_drag);                    // WebKit passes plain moves to the page only in a key window
        NSDate* variant_start = [NSDate date];
        probe.set_norm(kDrive, 0.5);
        probe.set_norm(kBypass, 0.0);
        spin(0.3);
        int bad3 = 0;
        std::string why;
        for (int c = 1; c <= 5; ++c) {
            probe.reset({kDrive, kBypass});
            const NSPoint kd = element_point(wk, kDriveSel), pw = element_point(wk, kBypassSel);
            const double step = (c % 2) ? -12.0 : 12.0;         // window coordinates are y-up: odd cycles drag down
            const double start = probe.norm(kDrive);
            mouse(w.win, NSEventTypeLeftMouseDown, kd);
            spin(0.05);
            for (int i = 1; i <= 3; ++i) {
                mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + step * i));
                spin(0.05);
            }
            if (v.tail == kReleasePoint) {                      // the release point: a dragged event moving nothing
                mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + step * 3));
                spin(0.05);
            }
            spin(0.1);                                          // under the 250 ms the hardware fallback waits
            const double dragged = probe.norm(kDrive);
            // count the moves the page gets: the check is void if WebKit dropped them
            js(wk, "window.__moves = 0; if (!window.__movesOn) { window.__movesOn = 1; "
                   "addEventListener('pointermove', () => ++window.__moves, true); } 0");
            if (v.hw_up) hardware_up();                         // released; no event says so (latched: not even
                                                                // the hardware state)
            if (v.tail == kStale) js(wk, "gyre.nativeDragged(); 0");
            auto move = [&](NSPoint p) {
                if (as_drag) mouse(w.win, NSEventTypeLeftMouseDragged, p);
                else moved_path = webkit_mouse_moved(w.win, wk, p, v.areas);
            };
            if (steps)
                for (int i = 1; i <= 10; ++i) {
                    move(NSMakePoint(kd.x + (pw.x - kd.x) * i / 10.0, kd.y + step * 3 + (pw.y - kd.y - step * 3) * i / 10.0));
                    spin(0.01);
                }
            else
                move(pw);
            spin(0.15);
            const double moved = probe.norm(kDrive);
            const int page_moves = std::atoi(js(wk, "String(window.__moves)").c_str());
            click(w.win, pw);
            spin(0.2);
            const double after = probe.norm(kDrive);
            const bool ok = std::abs(dragged - start) > 0.01 && (as_drag || page_moves > 0) &&
                            std::abs(moved - dragged) < kTol && std::abs(after - dragged) < kTol &&
                            probe.norm(kBypass) >= 0.5 == (c % 2 == 1) && drive_text(wk) == norm_text(after) &&
                            pairing_violation(probe.log).empty();
            if (!ok) {
                ++bad3;
                char t[200];
                std::snprintf(t, sizeof t, " [cycle %d: start %.4f, dragged %.4f, after the moves %.4f (%d reached the page), "
                              "after Power %.4f]", c, start, dragged, moved, page_moves, after);
                why += t;
            }
        }
        std::snprintf(buf, sizeof buf, "Live 12 VST 3 P3 pattern (%s%s%s): release lost, the pointer moves to Power, then "
                                       "the Power click, 5 cycles: Drive keeps its dragged value (%d bad)", variant,
                      as_drag ? "" : ", via ", as_drag ? "" : moved_path, bad3);
        check(bad3 == 0, buf, why);
        if (v.areas == Areas::kWebKitFirst && steps) {
            // the drag trace (opt-in; on here through MAP_GYRE_TRACE) reads back from the unified log: per drag, the
            // press with its hardware flag, the plain moves with the event type and the (latched) hardware state, the
            // page's pointermove with its buttons, and how each drag ended
            spin(0.5);
            const std::vector<std::string> lines = gyre_log_since(variant_start);
            auto count = [&](std::initializer_list<const char*> parts) {
                int n = 0;
                for (const std::string& l : lines) {
                    bool all = true;
                    for (const char* p : parts) all = all && l.find(p) != std::string::npos;
                    n += all;
                }
                return n;
            };
            const int presses = count({"trace native: press at the web view: LeftMouseDown", "hardware down at the press 1",
                                       "pressedMouseButtons 1"});
            const int moves = count({"trace native: plain mouse move over the web view: MouseMoved", " open",
                                     "pressedMouseButtons 1"});
            const int page = count({"trace page: pointermove buttons 1 button -1", "hw true", "-> held true"});
            const int gated = count({"page: drag ended: move without a dragged event (its release was lost)"});
            const int released = count({"release (plain mouse move (no button is down)) ends the page's drag"});
            std::snprintf(buf, sizeof buf, "drag trace in the unified log (%s): %zu lines; presses with the hardware flag %d, "
                                           "plain moves during the press %d, page pointermoves with buttons 1 %d; drags "
                                           "ended by the page on a move without a dragged event %d, by the native plain-move "
                                           "watch %d (5 cycles)", variant, lines.size(), presses, moves, page, gated, released);
            check(presses >= 5 && moves >= 5 && page >= 5 && gated == 5 && released == 5, buf);
        }
        set_as_key(w.win, false);
        probe.set_norm(kBypass, 0.0);
        spin(0.2);
    }

    // a real drag (button down, dragged events) that a plain move to where the pointer already is interrupts (a stray
    // re-send; AppKit does not send plain moves during a press, but one that moves nothing must not end the drag): the
    // drag goes on, and the release ends it normally
    {
        set_as_key(w.win, true);
        probe.set_norm(kDrive, 0.5);
        spin(0.3);
        probe.reset({kDrive});
        const NSPoint kd = element_point(wk, kDriveSel);
        mouse(w.win, NSEventTypeLeftMouseDown, kd);
        spin(0.05);
        for (int i = 1; i <= 3; ++i) {
            mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + 6.0 * i));
            spin(0.03);
        }
        spin(0.05);
        const double mid = probe.norm(kDrive);
        webkit_mouse_moved(w.win, wk, NSMakePoint(kd.x, kd.y + 18.0), Areas::kWebKitFirst);   // where the pointer is
        spin(0.05);
        const bool open_after_stray = js(wk, "String(gyre.dragging())") == "true";
        for (int i = 4; i <= 6; ++i) {
            mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + 6.0 * i));
            spin(0.03);
        }
        spin(0.05);
        const double later = probe.norm(kDrive);
        mouse(w.win, NSEventTypeLeftMouseUp, NSMakePoint(kd.x, kd.y + 36.0));
        spin(0.2);
        std::snprintf(buf, sizeof buf, "a plain move to where the pointer is, during a real drag, does not end it: still "
                                       "dragging %s, Drive %.4f -> %.4f -> %.4f, ended by the release, gestures pair",
                      open_after_stray ? "yes" : "no", 0.5, mid, later);
        check(open_after_stray && mid > 0.5 + 0.01 && later > mid + 0.01 && js(wk, "String(gyre.dragging())") == "false" &&
                  pairing_violation(probe.log).empty(), buf, pairing_violation(probe.log));
        set_as_key(w.win, false);
        spin(0.2);
    }

    // P3: ten rounds of drag Drive (a little), release, click Power at once; every other round loses the mouse-up
    probe.set_norm(kDrive, 0.675);                      // 5.40x, as in the controlled series
    spin(0.3);
    int bad = 0;
    std::string where;
    for (int r = 0; r < 10; ++r) {
        probe.reset({kDrive, kBypass});
        const NSPoint kd = element_point(wk, kDriveSel);
        mouse(w.win, NSEventTypeLeftMouseDown, kd);
        spin(0.03);
        for (int i = 1; i <= 4; ++i) {
            mouse(w.win, NSEventTypeLeftMouseDragged, NSMakePoint(kd.x, kd.y + ((r % 4) < 2 ? 2.0 : -2.0) * i));
            spin(0.02);
        }
        if (r % 2 == 0) mouse(w.win, NSEventTypeLeftMouseUp, NSMakePoint(kd.x, kd.y + ((r % 4) < 2 ? 8.0 : -8.0)));
        spin(0.1);
        const double before_click = probe.norm(kDrive);
        click(w.win, element_point(wk, kBypassSel));
        spin(0.15);
        const bool ok = std::abs(probe.norm(kDrive) - before_click) < kTol && drive_text(wk) == norm_text(probe.norm(kDrive)) &&
                        gesture_violation(probe.log).empty();
        if (!ok) { ++bad; where += " " + std::to_string(r); }
    }
    std::snprintf(buf, sizeof buf, "P3: 10 x (drag Drive, release or lose the release, click Power at once): Power never "
                                   "moves Drive, page and host agree, gestures pair (%d bad:%s)", bad, where.c_str());
    check(bad == 0, buf);
    probe.set_norm(kBypass, 0.0);
    spin(0.2);
}

/* #105 Live 12 AU P3 blocker: the Power button and the end of the footer were cut off at the window's right edge. The
 * cause was in the page (a long footer widened the faceplate past its slot), not the window size. For each zoom the
 * re-test uses (75 %, 100 %), both views, and two footers (the defaults; the legacy engine with the meters running,
 * the longest), check: the host's view is the size the page asked for and the web view fills it; the page's plugin box
 * fits the viewport; the plate keeps its slot; Power and the gear lie inside the plate and the viewport, and are what is
 * under their centres; nothing overflows the head, footer or plate; a real click on Power toggles Bypass.
 * What this does not prove: how Live sizes its AU window. Nina's screenshots show Live's window at the requested size
 * (about 1000 x 600 pt for VST 3 at 100 %, 750 x 450 for the AU at 75 %); this checks everything inside that. */
void layout_checks(Window& w, WKWebView* wk, Probe& probe, const char* fmt, const std::function<NSSize()>& host_size) {
    using namespace mapvs;
    char buf[400];
    const char* live_meters =
        "gyre.onHost({m:{w:Date.now(),pk:[0.1,0.1],rms:[0.05,0.05],in:[0.1,0.1],inr:[0.05,0.05],s:{samples:1,it:1,max:1,"
        "nc:0,rs:0,ol:0,rec:0,nfi:0,nfo:0},a:{valve:1,quality:1,mode:0,bias6:0,exp:0,lat:82,fs:48000},run:1}}); 0";
    int bad = 0;
    std::string where;
    for (double zoom : {0.75, 1.0})
        for (const char* view : {"user", "dev"})
            for (int legacy = 0; legacy < 2; ++legacy) {
                probe.set_norm(kValve, index_to_norm(legacy ? k12AX7 : k6AS6, kNumValves));
                probe.set_norm(kBypass, 0.0);
                char z[120];
                std::snprintf(z, sizeof z, "gyre.state.zoom = %g; gyre.setView('%s'); 0", zoom, view);
                js(wk, z);
                spin(0.5);
                if (legacy) { js(wk, live_meters); spin(0.06); }
                const std::string m = js(wk,
                    "(() => { const q = s => document.querySelector(s), r = s => q(s).getBoundingClientRect(); "
                    "const p = r('.plugin'), pl = r('.plate'), out = []; const ok = (c, why) => { if (!c) out.push(why); }; "
                    "const inside = (a, b, t) => a.left >= b.left - t && a.right <= b.right + t && a.top >= b.top - t && a.bottom <= b.bottom + t; "
                    "const vp = {left: 0, top: 0, right: innerWidth, bottom: innerHeight}; "
                    "ok(inside(p, vp, 0.6), 'plugin outside the viewport'); "
                    "ok(Math.abs((p.width - pl.width) - 44 * (p.width / (q('.plugin').classList.contains('dev') ? 1200 : 1000))) < 1.0, "
                    "'plate wider than its slot: ' + pl.width.toFixed(1)); "
                    "for (const s of ['#power', '#gear', '#viewseg']) { const e = r(s); ok(inside(e, pl, 0.6) && inside(e, vp, 0.6), s + ' outside'); "
                    "  const c = document.elementFromPoint(e.left + e.width / 2, e.top + e.height / 2); ok(c && q(s).contains(c), s + ' covered'); } "
                    "for (const s of ['.head', '.foot', '.plate', '.toolbar']) { const e = q(s); if (e && e.offsetParent !== null) "
                    "  ok(e.scrollWidth <= e.clientWidth + 1, s + ' overflows ' + e.scrollWidth + ' > ' + e.clientWidth); } "
                    "return out.length ? out.join('; ') : 'ok'; })()");
                const NSSize hs = host_size();
                const NSRect wf = [wk frame];
                const double ww = std::round((std::string(view) == "dev" ? 1200 : 1000) * zoom),
                             wh = std::round((std::string(view) == "dev" ? 800 : 600) * zoom);
                const bool sized = std::abs(hs.width - ww) < 0.5 && std::abs(hs.height - wh) < 0.5 &&
                                   std::abs(wf.size.width - hs.width) < 0.5 && std::abs(wf.size.height - hs.height) < 0.5;
                // a real click on Power toggles Bypass (re-measured after the size change)
                const double b0 = probe.norm(kBypass);
                if (legacy) { js(wk, live_meters); spin(0.03); }
                click(w.win, element_point(wk, "#power"));
                spin(0.2);
                const bool toggled = (probe.norm(kBypass) >= 0.5) != (b0 >= 0.5);
                if (m != "ok" || !sized || !toggled) {
                    ++bad;
                    std::snprintf(buf, sizeof buf, " [%g %s %s: %s; host view %.0fx%.0f want %.0fx%.0f, web view %.0fx%.0f; power click %s]",
                                  zoom, view, legacy ? "legacy+meters" : "default", m.c_str(), hs.width, hs.height, ww, wh,
                                  wf.size.width, wf.size.height, toggled ? "ok" : "no toggle");
                    where += buf;
                }
            }
    std::snprintf(buf, sizeof buf, "%s: at 75 %% and 100 %%, user and dev views, default and longest footer, the whole header "
                                   "(Power, gear, view switch) and footer lie inside the faceplate and the view, the host view is the "
                                   "requested size, and Power is clickable", fmt);
    check(bad == 0, buf, where);
    probe.set_norm(kValve, index_to_norm(k6AS6, kNumValves));
    probe.set_norm(kBypass, 0.0);
    js(wk, "gyre.state.zoom = 1; gyre.setView('user'); 0");
    spin(0.5);
}

/* Before closing (PR #149 review): change the UI state the page keeps (notes, a standby-slot edit, zoom) and leave an
 * edit gesture open, then close at once. Returns the slot B snapshot to compare after reopening. */
std::string prepare_close(NSWindow* win, WKWebView* wk, Probe& probe) {
    show_view(wk, "dev");
    js(wk, "(e => { e.value = 'kept notes'; e.dispatchEvent(new Event('input')); })(document.getElementById('notes-b'))");
    click_sel(win, wk, "#b-seg-filter6 b[data-value=\"2\"]");       // standby B: filter 7k (snapshot only)
    js(wk, "document.querySelector('#s-zoom b[data-value=\"1.25\"]').click()");
    const std::string b = js(wk, "JSON.stringify(gyre.state.slots.B)");
    probe.reset({mapvs::kDrive});
    js(wk, "gyre_begin(0); gyre_set(0, 0.33); 0");                   // no end: the close must end it
    spin(0.05);
    return b;
}
void check_after_close(Probe& probe, const char* what) {
    std::string seq;
    for (const Ev& x : probe.log) seq += std::string(1, x.type) + std::to_string(x.id) + " ";
    check(seq == "b0 p0 e0 " && gesture_violation(probe.log).empty(), what, seq);
}
void check_reopened(WKWebView* wk, const std::string& slot_b) {
    const bool ok = wk && wait_for([&] { return js(wk, "document.documentElement.classList.contains('ready') ? 'y' : 'n'") == "y"; });
    const std::string view = ok ? js(wk, "gyre.state.view") : "", zoom = ok ? js(wk, "String(gyre.state.zoom)") : "",
                      notes = ok ? js(wk, "document.getElementById('notes-b').value") : "",
                      b = ok ? js(wk, "JSON.stringify(gyre.state.slots.B)") : "";
    check(view == "dev" && zoom == "1.25" && notes == "kept notes" && b == slot_b,
          "closed right after the changes, reopened: view, zoom, slot B notes and slot B's standby edit kept (UI state "
          "saved on each change, per instance)", view + " " + zoom + " '" + notes + "'");
    js(wk, "document.querySelector('#s-zoom b[data-value=\"1\"]').click()");
    show_view(wk, "user");
}

/* a knob drag whose mouse-up never comes, then the editor closes: the host gets exactly one end for it */
void lost_up_drag(NSWindow* win, WKWebView* wk, Probe& probe) {
    show_view(wk, "user");
    probe.reset({mapvs::kDrive});
    const NSPoint k = element_point(wk, kDriveSel);
    mouse(win, NSEventTypeLeftMouseDown, k);
    spin(0.05);
    for (int i = 1; i <= 5; ++i) {
        mouse(win, NSEventTypeLeftMouseDragged, NSMakePoint(k.x, k.y + 4.0 * i));
        spin(0.03);
    }
    spin(0.2);
}
void check_lost_up_close(Probe& probe, const char* what) {
    int b = 0, e = 0;
    for (const Ev& x : probe.log) { b += x.type == 'b'; e += x.type == 'e'; }
    check(b == 1 && e == 1 && gesture_violation(probe.log).empty(), what,
          fmt_d("%.0f begins", double(b)) + fmt_d(", %.0f ends", double(e)));
}
std::string table_expected() {
    using namespace mapvs;
    std::string e;
    auto num = [](double v) { char b[32]; std::snprintf(b, sizeof b, "%g", v); return std::string(b); };
    auto range = [&](int id, const Range& r) { e += std::to_string(id) + ":range:" + num(r.min) + ":" + num(r.max) + ":" + num(r.def) + "|"; };
    auto list = [&](int id, const char* const* names, int n, int def) {
        e += std::to_string(id) + ":list:" + std::to_string(n) + ":" + std::to_string(def);
        for (int i = 0; i < n; ++i) e += std::string(":") + names[i];
        e += "|";
    };
    range(kDrive, kDriveRange); range(kBias, kBiasRange); range(mapvs::kOutput, kOutputRange);
    list(kQuality, kQualityNames, kNumQualities, kQualityDefault);
    e += std::to_string(kBypass) + ":bool|";
    list(kValve, kValveNames, kNumValves, kValveDefault);
    range(kBias6, kBias6Range);
    list(kMode6, kMode6Names, kNumModes6, kMode6Default);
    list(kFilter6, kFilter6Names, kNumFilters6, kFilter6Default);
    list(kMath6, kMath6Names, kNumMaths6, kMath6Default);
    static_assert(kNumParams == 10, "a new parameter: add it to table_expected()");
    return e;
}

void snapshot(WKWebView* wk, const std::string& path) {
    if (path.empty()) return;
    auto done = std::make_shared<bool>(false);       // heap: see js()
    NSString* out = [NSString stringWithUTF8String:path.c_str()];
    [wk takeSnapshotWithConfiguration:nil completionHandler:^(NSImage* img, NSError*) {
        if (img) {
            CGImageRef cg = [img CGImageForProposedRect:nullptr context:nil hints:nil];
            NSBitmapImageRep* rep = [[NSBitmapImageRep alloc] initWithCGImage:cg];
            [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:out atomically:YES];
            [rep release];
        }
        *done = true;
    }];
    wait_for([&] { return *done; }, 5.0);
    std::printf("  info  snapshot %s\n", path.c_str());
}
std::string g_snap_dir;

// the page shows a view (and the host has resized the editor to it)
void show_view(WKWebView* wk, const char* view) {
    js(wk, std::string("gyre.setView('") + view + "')");
    spin(0.5);
}

/* Everything that goes through the page and the bridge, for either format. probe records what the host saw. */
void editor_checks(Window& w, WKWebView* wk, Probe& probe, const char* fmt) {
    using namespace mapvs;
    check(wait_for([&] { return [[wk title] isEqualToString:@"Gyre"]; }), "page served from memory (document.title)");
    // MAP_UI_TEST_OLD_PAGE=1: running against a build from before the native press tracking (95630a6 and earlier), whose
    // page needed this switch for synthetic events; the current page has no such switch (a before / after comparison)
    if (getenv("MAP_UI_TEST_OLD_PAGE"))
        wait_for([&] { return js(wk, "window.gyre ? (gyre.syntheticEvents = true, 'y') : 'n'") == "y"; });
    if (getenv("MAP_UI_TEST_TIMES")) {
        const double t0 = elapsed();
        for (int i = 0; i < 20; ++i) js(wk, "1");
        std::printf("  info  js round trip %.1f ms\n", (elapsed() - t0) / 20 * 1000);
    }

    check(wait_for([&] { return js(wk, "window.gyreHostFormat") == fmt; }), (std::string("page sees format ") + fmt).c_str());
    check(wait_for([&] { return js(wk, "document.documentElement.classList.contains('ready') ? 'y' : 'n'") == "y"; }),
          "page started (slots built, view shown)");
    const std::string table = js(wk, "gyreTable.params.map(p => p.id + ':' + p.kind + (p.kind === 'range' ? ':' + p.min + ':' + "
                                     "p.max + ':' + p.def : p.kind === 'list' ? ':' + p.items.length + ':' + p.def + ':' + "
                                     "p.items.join(':') : '') + '|').join('')");
    check(table == table_expected(), "the page's parameter table is map_params.h's (ids, kinds, ranges, defaults, names)",
          table == table_expected() ? "" : table);
    {
        // the factors the page shows for each Quality item are the cores' (#113: the 6AS6 tiers by host rate)
        std::string want, got;
        for (double fs : {22050.0, 44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0})
            for (int q = 0; q < kNumQualities; ++q) {
                const int os12 = (q == kEco ? dkcore::ECO : q == kHQ ? dkcore::HQ : dkcore::STANDARD).os;
                want += std::to_string(dk6as6::tier_os(dk6as6::Tier(q), fs)) + "/" + std::to_string(os12) + " ";
                got += js(wk, "gyre.osFactor(" + std::to_string(k6AS6) + "," + std::to_string(q) + "," + std::to_string(fs) +
                                  ") + '/' + gyre.osFactor(" + std::to_string(k12AX7) + "," + std::to_string(q) + "," +
                                  std::to_string(fs) + ")") + " ";
            }
        check(got == want, "the page's Quality factors are the cores' (6AS6 tier_os at 22.05-192 kHz, 12AX7 fixed)",
              got == want ? "" : "page " + got + "| cores " + want);
        const std::string labels = js(wk, "[...document.querySelectorAll('#s-quality b')].map(b => b.textContent).join(',')");
        check(labels == "Eco 8×,Standard 16×,HQ 32×", "settings: the 6AS6 Quality items at 48 kHz read Eco 8×, Standard 16×, HQ 32×",
              labels);
    }
    show_view(wk, "user");
    snapshot(wk, g_snap_dir.empty() ? "" : g_snap_dir + "/" + fmt + "-user.png");

    // host -> page
    probe.set_norm(kDrive, 0.5);
    check(wait_for([&] { return js(wk, "document.getElementById('u-drive-val').textContent") == "4.00×"; }),
          "host automation (Drive 0.5) shown by the page (4.00×)");
    probe.set_norm(kBias6, to_norm(kBias6Range, 0.3));
    check(wait_for([&] { return js(wk, "document.getElementById('u-bias-val').textContent") == "0.300 mA"; }),
          "host automation (6AS6 Bias 0.3 mA) shown by the page");

    // page -> host: one gesture
    probe.reset({kDrive});
    drag(w.win, element_point(wk, kDriveSel), 40);
    spin(0.2);
    int b = 0, p = 0, e = 0;
    for (const Ev& x : probe.log) { b += x.type == 'b'; p += x.type == 'p'; e += x.type == 'e'; }
    check(b == 1 && e == 1 && p > 0 && gesture_violation(probe.log).empty() && probe.log.front().id == kDrive,
          "knob drag: one begin, performs, one end, all on Drive");
    check(probe.norm(kDrive) > 0.5, "knob drag raised Drive on the host");
    // malformed arguments (PR #149 review): every parameter unchanged and nothing in the host's gesture log
    {
        double before[kNumParams];
        for (int i = 0; i < int(kNumParams); ++i) before[i] = probe.norm(i);
        probe.reset({});
        js(wk, "gyre_set(0, NaN); gyre_set(0, 7); gyre_set(99, 0.5); gyre_set(0, -1); gyre_set(-1, 0.5); "
               "gyre_set(1.5, 0.5); gyre_set(2.9999, 0.1); gyre_set(NaN, 0.5); gyre_set(Infinity, 0.5); gyre_set(1e300, 0.5); "
               "gyre_set(-0.5, 0.5); gyre_set('0', 0.5); gyre_set(0, '0.5'); gyre_set(0, Infinity); gyre_set(" +
               std::to_string(kNumParams) + ", 0.5); "
               "gyre_set(); gyre_begin(4.5); gyre_end(2.25); gyre_begin(NaN); gyre_begin(1e20); gyre_end(-3); "
               "gyre_focusMode(1.5); gyre_focusMode(NaN); gyre_focusMode(7); gyre_textFocus(NaN); gyre_drag(0.5); 0");
        const std::string rz = js(wk, "gyre_resize(1140.5, 600).then(r => window.__rz = r); 0");
        spin(0.4);
        bool same = true;
        for (int i = 0; i < int(kNumParams); ++i) same = same && probe.norm(i) == before[i];
        const std::string fm = js(wk, "String(gyre.state.keys.mode)");
        check(same && probe.log.empty() && fm == "3" && js(wk, "String(window.__rz)") == "false",
              "malformed ids and values from the page (fractions, NaN, inf, 1e300, strings, out of range, unknown) "
              "change no parameter and reach the host as no gesture; focus mode and resize refuse them too",
              fmt_d("%.0f host events", double(probe.log.size())) + ", focus mode " + fm);
        (void)rz;
    }

    // the native gesture guard (map_webui.h): pairing holds whatever the page sends
    probe.reset({kDrive, kBypass, int(mapvs::kOutput)});
    js(wk, "gyre_begin(0); gyre_set(0, 0.3); gyre_begin(4); gyre_set(4, 1); gyre_end(4); gyre_set(2, 0.5); gyre_end(7); "
           "gyre_end(0); gyre_begin(0); gyre_begin(0); gyre_set(0, 0.31); gyre_ready()");
    spin(0.4);
    std::string seq;
    for (const Ev& x : probe.log) if (x.type != 'p') seq += std::string(1, x.type) + std::to_string(x.id) + " ";
    check(gesture_violation(probe.log).empty() && seq == "b0 e0 b4 e4 b2 e2 b0 e0 ",
          "gesture guard: a begin on another id ends the open one, a set outside a gesture is wrapped, stray ends and "
          "repeated begins are ignored, a page reload ends the open gesture", seq);
    probe.set_norm(kBypass, 0.0);
    spin(0.2);

    // the #105 Bypass -> Drive bug (Live 12, VST 3), focus modes 2 and 3
    for (int mode : {2, 3}) bypass_drive_checks(w.win, wk, probe, mode, kDriveSel, kBypassSel, kDrive, kBypass);
    js(wk, "gyre_focusMode(3)");
    smoke_p3_p4_checks(w, wk, probe);
    if (getenv("MAP_UI_TEST_BUG_ONLY")) return;         // a quick run of the #105 regressions alone

    // dev view
    show_view(wk, "dev");
    snapshot(wk, g_snap_dir.empty() ? "" : g_snap_dir + "/" + fmt + "-dev.png");
    // T: the bias knob never goes above the cap (the engine caps it too); from below it (0.25 mA)
    probe.set_norm(kMode6, index_to_norm(kT, kNumModes6));
    probe.set_norm(kBias6, to_norm(kBias6Range, 0.25));
    spin(0.3);
    drag(w.win, element_point(wk, kFocusKnobSel), 120);
    spin(0.2);
    const double cap = to_norm(kBias6Range, kTBiasCapMa);
    check(probe.norm(kBias6) <= cap + 1e-9 && probe.norm(kBias6) > to_norm(kBias6Range, 0.25),
          fmt_d("T: dragging the 6AS6 Bias up stops at the %g mA cap", kTBiasCapMa).c_str(),
          fmt_d("bias6 norm %.4f", probe.norm(kBias6)));
    probe.set_norm(kMode6, index_to_norm(kP1, kNumModes6));
    spin(0.2);

    // the 6AS6 Maths selector (#192's parameter, in the dev view): a click is one host gesture on Maths; the host's value
    // is shown
    {
        const std::string slot = js(wk, "gyre.state.listening") == "B" ? "b" : "a";
        probe.reset({kMath6});
        click(w.win, element_point(wk, ("#" + slot + "-seg-math6 b[data-value=\"1\"]").c_str()));
        spin(0.2);
        int bm = 0, pm = 0, em = 0;
        bool only = true;
        for (const Ev& x : probe.log) { bm += x.type == 'b'; pm += x.type == 'p'; em += x.type == 'e'; only = only && x.id == kMath6; }
        const bool exact = index_from_norm(probe.norm(kMath6), kNumMaths6) == kExact;
        probe.set_norm(kMath6, index_to_norm(kFast, kNumMaths6));
        const bool shown = wait_for([&] {
            return js(wk, "document.querySelector('#" + slot + "-seg-math6 b.on').dataset.value") == std::to_string(kFast);
        }, 1.5);
        char why[160];
        std::snprintf(why, sizeof why, "exact %d, begins %d, performs %d, ends %d, only Maths %d, shown %d", exact, bm, pm, em,
                      only, shown);
        check(exact && bm == 1 && em == 1 && pm >= 1 && only && pairing_violation(probe.log).empty() && shown,
              "dev view Maths: Exact is one host gesture on Maths only, and the host's Fast is shown", why);
    }

    // A / B: slots are full parameter snapshots; switching applies the other slot as host edits
    probe.set_norm(kDrive, 0.25);
    spin(0.3);
    click(w.win, element_point(wk, "#copy-ab"));
    click(w.win, element_point(wk, "#ab-b"));
    check(js(wk, "gyre.state.listening") == "B" && std::abs(probe.norm(kDrive) - 0.25) < 1e-9,
          "A/B: copy A -> B, listen to B: nothing changes");
    probe.set_norm(kDrive, 0.75);
    probe.set_norm(kMode6, index_to_norm(kT, kNumModes6));
    spin(0.3);
    probe.reset({kDrive, kMode6});
    click(w.win, element_point(wk, "#ab-a"));
    spin(0.3);
    const bool back_a = std::abs(probe.norm(kDrive) - 0.25) < 1e-9 && index_from_norm(probe.norm(kMode6), kNumModes6) == kP1;
    const bool paired = gesture_violation(probe.log).empty();
    click(w.win, element_point(wk, "#ab-b"));
    spin(0.3);
    const bool back_b = std::abs(probe.norm(kDrive) - 0.75) < 1e-9 && index_from_norm(probe.norm(kMode6), kNumModes6) == kT;
    click(w.win, element_point(wk, "#swap"));
    spin(0.3);
    const bool swapped = js(wk, "gyre.state.listening") == "B" && std::abs(probe.norm(kDrive) - 0.25) < 1e-9;
    check(back_a && back_b && paired && swapped,
          "A/B: edits while listening to B stay in B; A and B switch Drive and Mode as host gestures; swap exchanges them");
    click(w.win, element_point(wk, "#ab-a"));
    probe.set_norm(kMode6, index_to_norm(kP1, kNumModes6));
    spin(0.2);

    // both bias controls in both slots (PR #149 review): host -> page, a live gesture on the right id, a standby edit
    // that sends nothing to the host (with the slot's own T cap), recall when switching slots
    {
        auto seg = [&](const char* slot, const char* key, int value) {
            // double quotes: element_point puts the selector in a single-quoted JS string
            click(w.win, element_point(wk, (std::string("#") + slot + "-seg-" + key + " b[data-value=\"" +
                                            std::to_string(value) + "\"]").c_str()));
        };
        auto slotv = [&](const char* slot, int id) {
            return std::atof(js(wk, std::string("String(gyre.state.slots.") + slot + "[" + std::to_string(id) + "])").c_str());
        };
        const double cap = to_norm(kBias6Range, kTBiasCapMa);
        constexpr double kTol = 1e-6;                    // the AU keeps plain values as float32
        probe.set_norm(kValve, index_to_norm(k6AS6, kNumValves));
        probe.set_norm(kMode6, index_to_norm(kP1, kNumModes6));
        probe.set_norm(kBias6, to_norm(kBias6Range, 0.2));   // below the T cap, with room to move
        spin(0.3);
        click(w.win, element_point(wk, "#copy-ab"));        // listening A; B = A
        // B (standby) 6AS6 bias: drag up; then B's mode T and drag far up: capped by B's own mode
        probe.reset({kBias6, kMode6});
        drag(w.win, element_point(wk, "#b-bias6 .kbody"), 20);
        const double b6 = slotv("B", kBias6);
        seg("b", "mode6", kT);
        drag(w.win, element_point(wk, "#b-bias6 .kbody"), 150);
        const double b6t = slotv("B", kBias6);
        const bool standby6 = probe.log.empty() && std::abs(probe.norm(kBias6) - to_norm(kBias6Range, 0.2)) < kTol &&
                              b6 > to_norm(kBias6Range, 0.2) && b6t <= cap + 1e-12 && b6t > b6;
        check(standby6, fmt_d("standby slot B: the 6AS6 Bias knob edits B's snapshot only (no host gesture, host value "
                              "unchanged), and B's own T mode caps it at %g mA", kTBiasCapMa).c_str(),
              fmt_d("B bias6 %.4f", b6) + fmt_d(" -> %.4f", b6t) + fmt_d(", %.0f host events", double(probe.log.size())));
        click(w.win, element_point(wk, "#ab-b"));
        spin(0.3);
        check(std::abs(probe.norm(kBias6) - b6t) < kTol && index_from_norm(probe.norm(kMode6), kNumModes6) == kT,
              "listen to B: the host gets B's 6AS6 Bias and Mode");
        click(w.win, element_point(wk, "#ab-a"));
        spin(0.3);
        check(std::abs(probe.norm(kBias6) - to_norm(kBias6Range, 0.2)) < kTol && index_from_norm(probe.norm(kMode6), kNumModes6) == kP1,
              "back to A: the host gets A's 6AS6 Bias and Mode back");

        // 12AX7 bias: A listening on the 12AX7 path
        probe.set_norm(kValve, index_to_norm(k12AX7, kNumValves));
        probe.set_norm(kBias, to_norm(kBiasRange, 1.4));
        spin(0.3);
        const std::string ro = js(wk, "document.querySelector('#a-bias12').parentElement.querySelector('.readout').textContent");
        check(ro == "1.40 × Rk", "host automation of the 12AX7 Bias (1.4 x Rk) shown in slot A's row", ro);
        probe.reset({kBias});
        hdrag(w.win, element_point(wk, "#a-bias12"), 40);
        int b = 0, e = 0;
        bool only1 = true;
        for (const Ev& x : probe.log) { b += x.type == 'b'; e += x.type == 'e'; only1 = only1 && x.id == kBias; }
        check(b == 1 && e == 1 && only1 && gesture_violation(probe.log).empty() && probe.norm(kBias) > to_norm(kBiasRange, 1.4),
              "slot A's 12AX7 Bias slider: one gesture on the 12AX7 Bias id (1), raising it");
        const double a12 = probe.norm(kBias);
        // B on the 12AX7 path too (a standby edit), then its slider: snapshot only
        seg("b", "valve", k12AX7);
        probe.reset({kBias});
        hdrag(w.win, element_point(wk, "#b-bias12"), -60);
        const double b12 = slotv("B", kBias);
        check(probe.log.empty() && std::abs(probe.norm(kBias) - a12) < kTol && b12 < a12,
              "standby slot B: the 12AX7 Bias slider edits B's snapshot only",
              fmt_d("B bias12 %.4f", b12) + fmt_d(", host %.4f", probe.norm(kBias)));
        click(w.win, element_point(wk, "#ab-b"));
        spin(0.3);
        const bool rb = std::abs(probe.norm(kBias) - b12) < kTol;
        click(w.win, element_point(wk, "#ab-a"));
        spin(0.3);
        check(rb && std::abs(probe.norm(kBias) - a12) < kTol, "switching slots recalls each slot's 12AX7 Bias on the host");
        probe.set_norm(kValve, index_to_norm(k6AS6, kNumValves));
        probe.set_norm(kMode6, index_to_norm(kP1, kNumModes6));
        click(w.win, element_point(wk, "#copy-ab"));
        spin(0.2);
    }

    // keyboard focus (dev view: it has the text fields)
    for (int mode = g_quick ? 3 : 0; mode <= 3; ++mode) {
        const int f = focus_checks(w.win, w.host, wk, mode);
        if (mode < 3) std::printf("  -> mode %d: %d of the checks above did not hold\n", mode, f);
    }
    js(wk, "gyre_focusMode(3)");
}

/* The preset selector (#144). The page's preset table is map_presets.h's; the bar names the preset the host's values
 * match (Init at the defaults, "Custom" after an edit); choosing one from the menu, or stepping with the arrows, selects
 * it through the format's own mechanism (current_preset: the VST 3 program parameter, the AU's PresentPreset), and the
 * host then has exactly the preset's values, with Quality and Maths untouched; the experimental preset carries the
 * experimental badge in the menu and the bar, and no other preset does. */
void preset_checks(Window& w, WKWebView* wk, Probe& probe, const char* fmt, const std::function<int()>& current_preset) {
    using namespace mapvs;
    show_view(wk, "user");
    {
        bool same = std::atoi(js(wk, "String(gyre.presets.length)").c_str()) == kNumPresets;
        std::string why;
        for (int i = 0; same && i < kNumPresets; ++i) {
            const std::string pre = "gyre.presets[" + std::to_string(i) + "]";
            same = js(wk, pre + ".name") == kPresets[i].name &&
                   js(wk, "String(" + pre + ".experimental)") == (kPresets[i].experimental ? "true" : "false") &&
                   js(wk, "String(Object.keys(" + pre + ".values).length)") == std::to_string(kNumPresetParams);
            for (std::uint32_t id : kPresetParamIds) {
                const double v = std::atof(js(wk, "String(" + pre + ".values[" + std::to_string(id) + "])").c_str());
                if (std::abs(v - preset_norm(kPresets[i], id)) > 1e-12) { same = false; why = kPresets[i].name; }
            }
        }
        check(same, "the page's presets are map_presets.h's (names, experimental flags, the values each sets)", why);
    }
    auto bar = [&] { return js(wk, "document.getElementById('pname').dataset.preset"); };
    auto bar_text = [&] { return js(wk, "document.getElementById('pname').textContent"); };
    for (int id = 0; id < int(kNumParams); ++id) probe.set_norm(id, default_norm(std::uint32_t(id)));
    check(wait_for([&] { return bar() == "0" && bar_text() == "Init"; }, 1.5), "at the defaults the bar names Init", bar_text());
    probe.set_norm(kDrive, 0.5);
    check(wait_for([&] { return bar() == "-1"; }, 1.5) && bar_text().rfind("Custom", 0) == 0,
          "after a host edit (Drive 4.00x) the bar reads Custom", bar_text());
    // the user's Quality and Maths, which a preset leaves alone
    probe.set_norm(kQuality, quality_to_norm(kHQ));
    probe.set_norm(kMath6, index_to_norm(kExact, kNumMaths6));
    spin(0.2);
    auto host_is = [&](int i) {
        bool ok = current_preset() == i;
        for (std::uint32_t id : kPresetParamIds) ok = ok && std::abs(probe.norm(int(id)) - preset_norm(kPresets[i], id)) < 1e-6;
        return ok && index_from_norm(probe.norm(kQuality), kNumQualities) == kHQ &&
               index_from_norm(probe.norm(kMath6), kNumMaths6) == kExact;
    };
    probe.reset({int(kProgramParamId)});
    click_sel(w.win, wk, "#pname");
    const bool menu = js(wk, "String(document.getElementById('pmenu').classList.contains('open'))") == "true";
    snapshot(wk, g_snap_dir.empty() ? "" : g_snap_dir + "/" + fmt + "-presets.png");
    click_sel(w.win, wk, "#pmenu .pitem[data-preset=\"2\"]");
    const bool picked = wait_for([&] { return host_is(2) && bar() == "2"; }, 2.0);
    const bool closed = js(wk, "String(document.getElementById('pmenu').classList.contains('open'))") == "false";
    check(menu && picked && closed && bar_text() == kPresets[2].name && pairing_violation(probe.log).empty(),
          (std::string(fmt) + ": the bar opens the preset menu; choosing Pentode Crunch selects it in the host (exactly its "
                              "values, Quality HQ and Maths Exact stay), the bar names it, the menu closes").c_str(),
          bar_text());
    click_sel(w.win, wk, "#preset-next");
    const bool next = wait_for([&] { return host_is(3) && bar() == "3"; }, 2.0);
    click_sel(w.win, wk, "#preset-prev");
    click_sel(w.win, wk, "#preset-prev");
    const bool prev = wait_for([&] { return host_is(1) && bar() == "1"; }, 2.0);
    check(next && prev, "the arrows step to the next and previous presets through the host");
    {
        const int exp = [] { for (int i = 0; i < kNumPresets; ++i) if (kPresets[i].experimental) return i; return -1; }();
        const std::string badges = js(wk, "[...document.querySelectorAll('#pmenu .pitem')].map(e => e.querySelector('.badge.exp') ? "
                                          "e.dataset.preset : '').filter(x => x).join(',')");
        bool ok = exp >= 0 && badges == std::to_string(exp);
        if (ok) {
            click_sel(w.win, wk, "#pname");
            click_sel(w.win, wk, ("#pmenu .pitem[data-preset=\"" + std::to_string(exp) + "\"]").c_str());
            ok = wait_for([&] { return host_is(exp) && bar() == std::to_string(exp); }, 2.0) &&
                 js(wk, "String(!!document.querySelector('#pname .badge.exp'))") == "true";
        }
        check(ok, "the experimental (P2) preset alone carries the experimental badge, in the menu and in the bar", badges);
    }
    // back to the defaults for what follows
    click_sel(w.win, wk, "#pname");
    click_sel(w.win, wk, "#pmenu .pitem[data-preset=\"0\"]");
    wait_for([&] { return host_is(0); }, 2.0);
    probe.set_norm(kQuality, default_norm(kQuality));
    probe.set_norm(kMath6, default_norm(kMath6));
    check(wait_for([&] { return bar() == "0" && current_preset() == 0; }, 1.5), "Init selected again: the defaults");
}

// ---- VST 3 -------------------------------------------------------------------------------------------------------
class TestHandler : public IComponentHandler {
public:
    int begins = 0, performs = 0, ends = 0;
    double last = -1;
    Probe* probe = nullptr;
    tresult PLUGIN_API beginEdit(Vst::ParamID id) override {
        ++begins;
        if (probe) probe->begin(int(id));
        return kResultOk;
    }
    tresult PLUGIN_API performEdit(Vst::ParamID id, ParamValue v) override {
        ++performs;
        last = v;
        if (probe) probe->perform(int(id), v);
        return kResultOk;
    }
    tresult PLUGIN_API endEdit(Vst::ParamID id) override {
        ++ends;
        if (probe) probe->end(int(id));
        return kResultOk;
    }
    tresult PLUGIN_API restartComponent(int32) override { return kResultOk; }
    tresult PLUGIN_API queryInterface(const TUID, void**) override { return kNoInterface; }
    uint32 PLUGIN_API addRef() override { return 1; }
    uint32 PLUGIN_API release() override { return 1; }
};

class TestFrame : public IPlugFrame {
public:
    NSView* host = nil;
    int resizes = 0;
    tresult PLUGIN_API resizeView(IPlugView* view, ViewRect* r) override {
        ++resizes;
        return view->onSize(r);
    }
    tresult PLUGIN_API queryInterface(const TUID, void**) override { return kNoInterface; }
    uint32 PLUGIN_API addRef() override { return 1; }
    uint32 PLUGIN_API release() override { return 1; }
};

int run_vst3(const std::string& path) {
    std::printf("== VST 3 editor (%s)\n", path.c_str());
    std::string err;
    auto module = VST3::Hosting::Module::create(path, err);
    if (!module) { std::printf("  FAIL load: %s\n", err.c_str()); return 1; }
    HostApplication hostapp;
    PluginContextFactory::instance().setPluginContext(static_cast<IHostApplication*>(&hostapp));
    auto factory = module->getFactory();
    IPtr<PlugProvider> provider;
    for (auto& ci : factory.classInfos())
        if (ci.category() == kVstAudioEffectClass) { provider = owned(new PlugProvider(factory, ci, true)); break; }
    IComponent* comp = provider ? provider->getComponent() : nullptr;   // sets up component + controller
    IEditController* ctrl = comp ? provider->getController() : nullptr;
    if (!ctrl) { std::printf("  FAIL: no controller\n"); return 1; }
    TestHandler handler;
    ctrl->setComponentHandler(&handler);

    Window w;
    TestFrame frame;
    {
        IPtr<IPlugView> view = owned(ctrl->createView(ViewType::kEditor));
        check(view != nullptr, "createView(\"editor\")");
        if (!view) return 1;
        check(view->isPlatformTypeSupported(kPlatformTypeNSView) == kResultTrue, "NSView platform type");
        view->setFrame(&frame);
        ViewRect r{};
        view->getSize(&r);
        check(view->attached((__bridge void*)w.host, kPlatformTypeNSView) == kResultTrue, "attached");
        WKWebView* wk = find_webview(w.host);
        check(wk != nil, "a WKWebView is in the host view");
        if (!wk) return 1;
        Probe probe;
        probe.norm = [ctrl](int id) { return ctrl->getParamNormalized(Vst::ParamID(id)); };
        probe.set_norm = [ctrl](int id, double v) { ctrl->setParamNormalized(Vst::ParamID(id), v); };
        handler.probe = &probe;
        editor_checks(w, wk, probe, "VST3");
        preset_checks(w, wk, probe, "VST3", [ctrl] {
            return mapvs::program_from_norm(ctrl->getParamNormalized(Vst::ParamID(mapvs::kProgramParamId)));
        });
        layout_checks(w, wk, probe, "VST 3", [&] { return [[find_webview(w.host) superview] frame].size; });
        handler.probe = nullptr;

        // resize: the page asks, the host (frame) calls onSize
        const int r0 = frame.resizes;
        js(wk, "gyre_resize(1140, 600).then(r => window.__r = r); 0");
        spin(0.3);
        const std::string res = js(wk, "String(window.__r)");
        check(res == "true" && frame.resizes == r0 + 1 && NSWidth([find_webview(w.host) frame]) == 1140,
              "page resize request -> IPlugFrame::resizeView -> onSize (1140 x 600)");
        ViewRect big(0, 0, 5000, 5000), small(0, 0, 10, 10);
        view->checkSizeConstraint(&big);
        view->checkSizeConstraint(&small);
        check(big.getWidth() == 2400 && big.getHeight() == 1600 && small.getWidth() == 750 && small.getHeight() == 450,
              "checkSizeConstraint: 75 % of the user view to 200 % of the dev view");
        std::printf("  info  devicePixelRatio %s (backing scale %.1f)\n", js(wk, "String(devicePixelRatio)").c_str(),
                    [w.win backingScaleFactor]);

        // meters end to end: run the processor like a host, hand its output parameters to the controller
        FUnknownPtr<IAudioProcessor> proc(comp);
        SpeakerArrangement st = SpeakerArr::kStereo;
        proc->setBusArrangements(&st, 1, &st, 1);
        comp->activateBus(kAudio, kInput, 0, true);
        comp->activateBus(kAudio, kOutput, 0, true);
        auto run_audio = [&](double fs, double amp) {
            ProcessSetup setup{kRealtime, kSample32, 512, fs};
            proc->setupProcessing(setup);
            comp->setActive(true);
            proc->setProcessing(true);
            HostProcessData data;
            data.prepare(*comp, 512, kSample32);
            ParameterChanges outs(64);
            data.outputParameterChanges = &outs;
            long ph = 0;
            int forwarded = 0;
            for (int blk = 0; blk < 200; ++blk) {
                for (int c = 0; c < 2; ++c)
                    for (int i = 0; i < 512; ++i)
                        data.inputs[0].channelBuffers32[c][i] = float(amp * std::sin(2.0 * M_PI * 440.0 * double(ph + i) / fs));
                ph += 512;
                data.numSamples = 512;
                outs.clearQueue();
                proc->process(data);
                for (int32 q = 0; q < outs.getParameterCount(); ++q) {
                    IParamValueQueue* qu = outs.getParameterData(q);
                    int32 off = 0;
                    ParamValue v = 0;
                    if (qu && qu->getPointCount() > 0 && qu->getPoint(qu->getPointCount() - 1, off, v) == kResultTrue) {
                        ctrl->setParamNormalized(qu->getParameterId(), v);
                        ++forwarded;
                    }
                }
                if (blk % 8 == 0) spin(0.01);
            }
            proc->setProcessing(false);            // the host stops: no more process() calls, nor output parameters
            comp->setActive(false);
            data.unprepare();
            return forwarded;
        };
        auto live_at = [&](double fs, double in_peak) {
            char q[400];
            std::snprintf(q, sizeof q, "gyre.state.meters && gyre.metersLive() && gyre.state.meters.a.fs === %.0f && "
                                       "gyre.state.meters.pk[0] > 0.005 && Math.abs(gyre.state.meters.in[0] - %g) < 0.01 && "
                                       "gyre.state.meters.s.samples > 0 ? 'y' : 'n'", fs, in_peak);
            return wait_for([&] { return js(wk, q) == "y"; }, 2.0);
        };
        {
            const int fw = run_audio(48000.0, 0.5);
            const bool got = live_at(48000.0, 0.5) || js(wk, "gyre.state.meters ? 'y' : 'n'") == "y";
            check(fw > 0 && got, "meters: processor output parameters -> controller -> page (48 kHz, output peak, "
                                 "input peak 0.5, solver samples)",
                  js(wk, "JSON.stringify(gyre.state.meters)").substr(0, 220));
            const std::string w0 = js(wk, "String(gyre.state.meters.w)");
            // the host has stopped: the page must not keep showing the last level as live
            const bool stale = wait_for([&] { return js(wk, "!gyre.metersLive() && document.getElementById('f-rate').textContent === 'not processing' ? 'y' : 'n'") == "y"; }, 2.0);
            check(stale, "meters: after the host stops processing, the levels go stale (needle and ladder fall, 'not processing')");
            run_audio(44100.0, 0.25);
            const bool resumed = live_at(44100.0, 0.25) &&
                                 std::atof(js(wk, "String(gyre.state.meters.w)").c_str()) > std::atof(w0.c_str());
            check(resumed, "meters: resumed at 44.1 kHz with another level: live again, the new rate and level, a newer "
                           "window number", js(wk, "JSON.stringify(gyre.state.meters)").substr(0, 160));
        }
        // close with an open edit (and a lost-up drag): exactly one matching end reaches the host; the UI state is kept
        handler.probe = &probe;
        const std::string slot_b = prepare_close(w.win, wk, probe);
        view->removed();
        check_after_close(probe, "VST 3: closing the editor with an open edit gesture ends it, once, on the same id");
        view = owned(ctrl->createView(ViewType::kEditor));
        view->setFrame(&frame);
        view->attached((__bridge void*)w.host, kPlatformTypeNSView);
        wk = find_webview(w.host);
        check_reopened(wk, slot_b);
        lost_up_drag(w.win, wk, probe);
        view->removed();
        check_lost_up_close(probe, "VST 3: closing during a drag whose mouse-up never came: one begin, one end");
        view = owned(ctrl->createView(ViewType::kEditor));
        view->setFrame(&frame);
        view->attached((__bridge void*)w.host, kPlatformTypeNSView);
        wk = find_webview(w.host);
        check(wk && wait_for([&] { return js(wk, "document.documentElement.classList.contains('ready') ? 'y' : 'n'") == "y"; }),
              "reopened after that");
        handler.probe = nullptr;
        js(wk, "gyre_focusMode(3)");
        view->removed();
    }

    // open / close cycles
    const double mb0 = resident_mb();
    int dealloced = 0;
    const int cycles = g_cycles;
    for (int i = 0; i < cycles; ++i) {
        if (i == cycles / 2) std::printf("  info  resident memory after %d cycles %.1f MB\n", i, resident_mb());
        id weak = nil;
        @autoreleasepool {
            IPtr<IPlugView> view = owned(ctrl->createView(ViewType::kEditor));
            view->attached((__bridge void*)w.host, kPlatformTypeNSView);
            WKWebView* wk = find_webview(w.host);
            objc_storeWeak(&weak, wk);
            wait_for([&] { return [[wk title] length] > 0; });
            view->removed();
            view = nullptr;
        }
        // outside the pool: the test's own autoreleased references (subviews arrays) are gone
        wait_for([&] { return objc_loadWeak(&weak) == nil; }, 2.0);
        dealloced += objc_loadWeak(&weak) == nil;
        objc_storeWeak(&weak, nil);
    }
    spin(0.5);
    check(dealloced == cycles, ("open / close x" + std::to_string(cycles) + ": every WKWebView deallocated (" +
                                std::to_string(dealloced) + ")").c_str());
    std::printf("  info  resident memory %.1f MB -> %.1f MB over %d cycles\n", mb0, resident_mb(), cycles);
    check([[w.host subviews] count] == 0, "no editor views left in the host view");
    ctrl->setComponentHandler(nullptr);
    provider = nullptr;
    PluginContextFactory::instance().setPluginContext(nullptr);
    return 0;
}

// ---- AU ----------------------------------------------------------------------------------------------------------
OSType fourcc(const char* s) {
    return OSType((std::uint32_t(std::uint8_t(s[0])) << 24) | (std::uint32_t(std::uint8_t(s[1])) << 16) |
                  (std::uint32_t(std::uint8_t(s[2])) << 8) | std::uint32_t(std::uint8_t(s[3])));
}

struct Gestures {
    int begins = 0, ends = 0, changes = 0;
    Probe* probe = nullptr;
};
void gesture_cb(void* ref, void*, const AudioUnitEvent* e, UInt64, AudioUnitParameterValue value) {
    auto* g = static_cast<Gestures*>(ref);
    const int id = int(e->mArgument.mParameter.mParameterID);
    if (e->mEventType == kAudioUnitEvent_BeginParameterChangeGesture) {
        if (id == mapvs::kDrive) ++g->begins;
        if (g->probe) g->probe->begin(id);
    }
    if (e->mEventType == kAudioUnitEvent_EndParameterChangeGesture) {
        if (id == mapvs::kDrive) ++g->ends;
        if (g->probe) g->probe->end(id);
    }
    if (e->mEventType == kAudioUnitEvent_ParameterValueChange) {
        if (id == mapvs::kDrive) ++g->changes;
        if (g->probe) g->probe->perform(id, mapvs::param_to_norm(std::uint32_t(id), double(value)));
    }
}

OSStatus au_input(void*, AudioUnitRenderActionFlags*, const AudioTimeStamp* ts, UInt32, UInt32 frames, AudioBufferList* io) {
    for (UInt32 c = 0; c < io->mNumberBuffers; ++c) {
        auto* d = static_cast<float*>(io->mBuffers[c].mData);
        for (UInt32 i = 0; i < frames; ++i) d[i] = float(0.5 * std::sin(2.0 * M_PI * 440.0 * (ts->mSampleTime + i) / 44100.0));
    }
    return noErr;
}

NSView* au_view_impl(AudioUnit au);
// +1, created inside its own pool, so that releasing it really deallocates it (no reference left in an outer pool)
NSView* au_view(AudioUnit au) {
    NSView* v = nil;
    @autoreleasepool { v = au_view_impl(au); }
    return v;
}
NSView* au_view_impl(AudioUnit au) {
    AudioUnitCocoaViewInfo info{};
    UInt32 size = sizeof info;
    if (AudioUnitGetProperty(au, kAudioUnitProperty_CocoaUI, kAudioUnitScope_Global, 0, &info, &size) != noErr)
        return nil;
    NSBundle* b = [NSBundle bundleWithURL:(__bridge NSURL*)info.mCocoaAUViewBundleLocation];
    Class cls = [b classNamed:(__bridge NSString*)info.mCocoaAUViewClass[0]];
    CFRelease(info.mCocoaAUViewBundleLocation);
    CFRelease(info.mCocoaAUViewClass[0]);
    if (!cls || ![cls conformsToProtocol:@protocol(AUCocoaUIBase)]) return nil;
    NSObject<AUCocoaUIBase>* f = [[cls alloc] init];
    NSView* v = [f uiViewForAudioUnit:au withSize:NSMakeSize(0, 0)];
    [v retain];
    [f release];
    return v;   // +1
}

/* The AU from a .component bundle, registered in this process only (its factory function, as the bundle's Info.plist
 * names it): tests a build without installing it, so nothing another checkout installed is replaced. */
AudioComponent register_au_bundle(const std::string& path, const AudioComponentDescription& d) {
    NSBundle* b = [NSBundle bundleWithPath:[NSString stringWithUTF8String:path.c_str()]];
    if (![b load]) return nullptr;
    NSString* fn = nil;
    for (NSDictionary* c in [b objectForInfoDictionaryKey:@"AudioComponents"])
        if ([c[@"subtype"] isEqualToString:@MAP_AU_SUBTYPE]) fn = c[@"factoryFunction"];
    if (!fn) return nullptr;
    auto factory = (AudioComponentFactoryFunction)CFBundleGetFunctionPointerForName(
        CFBundleGetBundleWithIdentifier((CFStringRef)[b bundleIdentifier]), (CFStringRef)fn);
    if (!factory) return nullptr;
    return AudioComponentRegister(&d, CFSTR("MAP project: Gyre (map_ui_test)"), 0x7fffffff, factory);
}

int run_au(const std::string& bundle) {
    std::printf("== AU editor (%s %s %s %s)\n", bundle.empty() ? "installed" : bundle.c_str(), MAP_AU_TYPE, MAP_AU_SUBTYPE,
                MAP_AU_MANUFACTURER);
    AudioComponentDescription d{fourcc(MAP_AU_TYPE), fourcc(MAP_AU_SUBTYPE), fourcc(MAP_AU_MANUFACTURER), 0, 0};
    AudioComponent comp = bundle.empty() ? AudioComponentFindNext(nullptr, &d) : register_au_bundle(bundle, d);
    if (!comp) {
        std::printf("  FAIL: component not found (%s)\n", bundle.empty() ? "install it first: run_checks.sh --au"
                                                                         : "the bundle did not load or register");
        return 1;
    }
    AudioUnit au = nullptr;
    if (AudioComponentInstanceNew(comp, &au) != noErr) { std::printf("  FAIL: instance\n"); return 1; }
    AudioUnitCocoaViewInfo info{};
    UInt32 size = sizeof info;
    check(AudioUnitGetProperty(au, kAudioUnitProperty_CocoaUI, kAudioUnitScope_Global, 0, &info, &size) == noErr,
          "kAudioUnitProperty_CocoaUI");
    if (info.mCocoaAUViewClass[0]) {
        std::printf("  info  view factory class %s\n", [(__bridge NSString*)info.mCocoaAUViewClass[0] UTF8String]);
        CFRelease(info.mCocoaAUViewBundleLocation);
        CFRelease(info.mCocoaAUViewClass[0]);
    }
    Gestures g;
    AUEventListenerRef listener = nullptr;
    AUEventListenerCreate(gesture_cb, &g, CFRunLoopGetMain(), kCFRunLoopDefaultMode, 0.0f, 0.0f, &listener);
    for (AudioUnitEventType t : {kAudioUnitEvent_BeginParameterChangeGesture, kAudioUnitEvent_EndParameterChangeGesture,
                                 kAudioUnitEvent_ParameterValueChange}) {
        AudioUnitEvent e{};
        e.mEventType = t;
        for (AudioUnitParameterID id = 0; id < mapvs::kNumParams; ++id) {
            e.mArgument.mParameter = {au, id, kAudioUnitScope_Global, 0};
            AUEventListenerAddEventType(listener, nullptr, &e);
        }
    }

    Window w;
    {
        // The test sends events and evaluates JS from main(): AppKit and WebKit autorelease objects that refer to the
        // view, which a host's event loop would drain every turn. This pool plays that part, so closing the view below
        // really deallocates it.
        NSView* v = nil;
        WKWebView* wk = nil;
        std::string slot_b;
        Probe probe;
        @autoreleasepool {
        v = au_view(au);
        check(v != nil, "the bundle's factory class returned a view");
        if (!v) return 1;
        [w.host addSubview:v];
        wk = find_webview(v);
        check(wk != nil, "a WKWebView is in the view");
        if (!wk) return 1;
        probe.norm = [au](int id) {
            AudioUnitParameterValue x = 0;
            AudioUnitGetParameter(au, AudioUnitParameterID(id), kAudioUnitScope_Global, 0, &x);
            return mapvs::param_to_norm(std::uint32_t(id), double(x));
        };
        probe.set_norm = [au](int id, double n) {     // host automation / undo: a parameter set, listeners notified
            const AudioUnitParameter p{au, AudioUnitParameterID(id), kAudioUnitScope_Global, 0};
            AUParameterSet(nullptr, nullptr, &p, AudioUnitParameterValue(mapvs::param_to_plain(std::uint32_t(id), n)), 0);
        };
        g.probe = &probe;
        editor_checks(w, wk, probe, "AU");
        spin(0.3);
        preset_checks(w, wk, probe, "AU", [au] {
            AUPreset p{};
            UInt32 size = sizeof p;
            if (AudioUnitGetProperty(au, kAudioUnitProperty_PresentPreset, kAudioUnitScope_Global, 0, &p, &size) != noErr)
                return -2;
            if (p.presetName) CFRelease(p.presetName);
            return int(p.presetNumber);
        });
        layout_checks(w, wk, probe, "AU", [&] { return [v frame].size; });
        g.probe = nullptr;
        // a host that sets a parameter without notifying listeners (AudioUnitSetParameter only, as an AU host may for
        // an undo): the page still follows (the editor polls the AU's values every tick)
        {
            show_view(wk, "user");
            AudioUnitSetParameter(au, mapvs::kDrive, kAudioUnitScope_Global, 0, 2.0f, 0);
            const bool shown = wait_for([&] { return drive_text(wk) == "2.00×"; }, 1.5);
            AudioUnitSetParameter(au, mapvs::kDrive, kAudioUnitScope_Global, 0, 5.5f, 0);
            const bool shown2 = wait_for([&] { return drive_text(wk) == "5.50×"; }, 1.5);
            check(shown && shown2, "AU: a parameter set without a listener notification (AudioUnitSetParameter) is shown "
                                   "by the page within 1.5 s", drive_text(wk));
        }
        js(wk, "gyre_resize(1140, 600)");
        spin(0.3);
        check(NSWidth([v frame]) == 1140 && NSHeight([v frame]) == 600, "page resize request -> view frame 1140 x 600");

        // meters end to end: render like a host; the view reads them through the AU's meter property
        {
            UInt32 maxf = 512;
            AudioUnitSetProperty(au, kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0, &maxf, sizeof maxf);
            AURenderCallbackStruct cb{au_input, nullptr};
            AudioUnitSetProperty(au, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &cb, sizeof cb);
            auto render = [&](double rate) {
                for (AudioUnitScope sc : {kAudioUnitScope_Input, kAudioUnitScope_Output}) {
                    Float64 r = rate;
                    AudioUnitSetProperty(au, kAudioUnitProperty_SampleRate, sc, 0, &r, sizeof r);
                }
                const OSStatus ini = AudioUnitInitialize(au);
                std::vector<float> l(512), r(512);
                struct { UInt32 n; AudioBuffer b[2]; } abl{2, {{1, 512 * 4, l.data()}, {1, 512 * 4, r.data()}}};
                AudioTimeStamp ts{};
                ts.mFlags = kAudioTimeStampSampleTimeValid;
                for (int blk = 0; blk < 200 && ini == noErr; ++blk) {
                    AudioUnitRenderActionFlags fl = 0;
                    abl.b[0].mData = l.data(); abl.b[1].mData = r.data();
                    AudioUnitRender(au, &fl, &ts, 0, 512, reinterpret_cast<AudioBufferList*>(&abl));
                    ts.mSampleTime += 512;
                    if (blk % 8 == 0) spin(0.01);
                }
                return ini;
            };
            auto live_at = [&](double fs) {
                char q[320];
                std::snprintf(q, sizeof q, "gyre.state.meters && gyre.metersLive() && gyre.state.meters.a.fs === %.0f && "
                                           "gyre.state.meters.pk[0] > 0.01 && gyre.state.meters.in[0] > 0.49 && "
                                           "gyre.state.meters.s.samples > 0 ? 'y' : 'n'", fs);
                return wait_for([&] { return js(wk, q) == "y"; }, 2.0);
            };
            const bool got = render(44100.0) == noErr && live_at(44100.0);
            check(got, "meters: render -> engine snapshot -> AU meter property -> page (output peak, input peak 0.5, solver samples)",
                  js(wk, "JSON.stringify(gyre.state.meters)").substr(0, 220));
            const std::string w0 = js(wk, "String(gyre.state.meters.w)");
            AudioUnitUninitialize(au);              // Cleanup: the engine is released, its last window retired
            const bool stopped = wait_for([&] { return js(wk, "gyre.state.meters.run === 0 && !gyre.metersLive() && "
                                                              "document.getElementById('f-rate').textContent === 'not processing' ? 'y' : 'n'") == "y"; }, 2.0);
            check(stopped, "meters: after AudioUnitUninitialize the page shows 'stopped' (run 0), not the last level");
            const bool resumed = render(48000.0) == noErr && live_at(48000.0) &&
                                 std::atof(js(wk, "String(gyre.state.meters.w)").c_str()) > std::atof(w0.c_str());
            check(resumed, "meters: reinitialized at 48 kHz: live again, the new rate, a newer window number",
                  js(wk, "JSON.stringify(gyre.state.meters)").substr(0, 160));
            AudioUnitUninitialize(au);
        }
        // close with an open edit (and a lost-up drag): exactly one matching end reaches the host; the UI state is kept
        g.probe = &probe;
        slot_b = prepare_close(w.win, wk, probe);
        }   // @autoreleasepool
        id weakv = nil;
        objc_storeWeak(&weakv, v);
        @autoreleasepool {
            [v removeFromSuperview];
            [v release];                            // the view deallocates: AUEditor ends the gesture, then disposes
        }
        spin(0.4);
        if (getenv("MAP_UI_TEST_DEBUG")) std::printf("  debug AU view deallocated: %s\n", objc_loadWeak(&weakv) ? "no" : "yes");
        objc_storeWeak(&weakv, nil);                                  // AU listener notifications arrive on the run loop
        check_after_close(probe, "AU: closing the view with an open edit gesture ends it, once, on the same id "
                                 "(through a still-valid event listener)");
        v = au_view(au);
        [w.host addSubview:v];
        wk = find_webview(v);
        check_reopened(wk, slot_b);
        lost_up_drag(w.win, wk, probe);
        @autoreleasepool {
            [v removeFromSuperview];
            [v release];
        }
        spin(0.4);
        check_lost_up_close(probe, "AU: closing during a drag whose mouse-up never came: one begin, one end");
        v = au_view(au);
        [w.host addSubview:v];
        wk = find_webview(v);
        check(wk && wait_for([&] { return js(wk, "document.documentElement.classList.contains('ready') ? 'y' : 'n'") == "y"; }),
              "reopened after that");
        g.probe = nullptr;
        js(wk, "gyre_focusMode(3)");
        [v removeFromSuperview];
        [v release];
    }
    const double mb0 = resident_mb();
    int dealloced = 0;
    const int cycles = g_cycles;
    for (int i = 0; i < cycles; ++i) {
        if (i == cycles / 2) std::printf("  info  resident memory after %d cycles %.1f MB\n", i, resident_mb());
        id weakv = nil, weakw = nil;
        @autoreleasepool {
            NSView* v = au_view(au);
            [w.host addSubview:v];
            WKWebView* wk = find_webview(v);
            objc_storeWeak(&weakv, v);
            objc_storeWeak(&weakw, wk);
            wait_for([&] { return [[wk title] length] > 0; });
            [v removeFromSuperview];
            [v release];
        }
        wait_for([&] { return objc_loadWeak(&weakv) == nil && objc_loadWeak(&weakw) == nil; }, 2.0);
        dealloced += objc_loadWeak(&weakv) == nil && objc_loadWeak(&weakw) == nil;
        objc_storeWeak(&weakv, nil);
        objc_storeWeak(&weakw, nil);
    }
    spin(0.5);
    check(dealloced == cycles, ("open / close x" + std::to_string(cycles) + ": every view and WKWebView deallocated (" +
                                std::to_string(dealloced) + ")").c_str());
    std::printf("  info  resident memory %.1f MB -> %.1f MB over %d cycles\n", mb0, resident_mb(), cycles);
    AUListenerDispose(listener);
    AudioComponentInstanceDispose(au);
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    @autoreleasepool {
        std::string vst3 = MAP_TEST_VST3_PATH;
        bool au = false;
        std::string au_bundle;
        for (int i = 1; i < argc; ++i) {
            if (std::string(argv[i]) == "--au") au = true;
            else if (std::string(argv[i]) == "--au-bundle" && i + 1 < argc) { au = true; au_bundle = argv[++i]; }
            else if (std::string(argv[i]) == "--cycles" && i + 1 < argc) g_cycles = std::atoi(argv[++i]);
            else if (std::string(argv[i]) == "--snap" && i + 1 < argc) g_snap_dir = argv[++i];
            else if (std::string(argv[i]) == "--quick") g_quick = true;
            else vst3 = argv[i];
        }
        std::setvbuf(stdout, nullptr, _IOLBF, 0);
        install_test_buttons();                         // the "hardware" button state is the test's (g_buttons)
        setenv("MAP_GYRE_TRACE", "1", 1);               // the editors' drag trace, at the default level (checked)
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [NSApp finishLaunching];
        int r = run_vst3(vst3);
        if (au) r |= run_au(au_bundle);
        std::printf("%s (%d failed checks)\n", (r == 0 && g_fail == 0) ? "PASS" : "FAIL", g_fail);
        return (r == 0 && g_fail == 0) ? 0 : 1;
    }
}
