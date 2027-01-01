/* map_webui.mm -- WebEditor (map_webui.h): choc's WKWebView in an NSView, with the #105 key-focus policy.
 *
 * Objective-C++, manual reference counting (no ARC), main thread only except WebEditor::set_param(). The gesture
 * guard and the bridge are described in map_webui.h.
 *
 * Key focus. choc creates its WKWebView subclass at run time (choc_WebView.h, "CHOCWebView_" + a unique suffix), one
 * class per binary. We add or replace these methods on that class, once, and look up the per-view state through an
 * associated object (nil once the WebEditor is gone, and then every method falls back to WebKit's behaviour):
 *   keyDown: keyUp: flagsChanged:     (a) no page text input focused -> straight to the next responder (the host)
 *   performKeyEquivalent:             (a) no page text input focused -> NO, so Cmd shortcuts reach the host's menus;
 *                                         otherwise choc's clipboard handling (Cmd C / X / V / Z / A)
 *   acceptsFirstMouse:                (b) YES: the first click on an inactive window acts
 *   acceptsFirstResponder / becomeFirstResponder
 *                                     (b) NO unless a page text input is focused
 *   resignFirstResponder              (c) if a text input had focus, blur it in the page
 * and (c): the page reports text-input focus (gyre_textFocus); the editor then makes the web view first responder,
 * and on blur hands first responder back to whatever had it before (or to the window).
 */
#import <Cocoa/Cocoa.h>
#include <CoreGraphics/CoreGraphics.h>

#include "map_webui.h"
#include "map_ui_params.h"

#include "choc/gui/choc_WebView.h"

#include <objc/message.h>
#include <os/log.h>
#include <objc/runtime.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

/* Diagnostics (#105 Live 12 smoke): what the editor saw and did, main thread only. To capture:
 *   log stream --predicate 'subsystem == "local.map.gyre"' --style compact */
static os_log_t gyre_log() {
    static os_log_t l = os_log_create("local.map.gyre", "editor");
    return l;
}
#define GYRE_LOG(...) os_log(gyre_log(), __VA_ARGS__)
/* The drag trace (below, Impl): off unless asked for. It is on while a client streams the subsystem at debug level
 *   log stream --level debug --predicate 'subsystem == "local.map.gyre"' --style compact
 * (the editor checks every tick), or with MAP_GYRE_TRACE set in the host's environment (then at the default level, so
 * `log show` keeps it). */
static const bool g_trace_env = std::getenv("MAP_GYRE_TRACE") != nullptr;
#define GYRE_TRACE(...) os_log_with_type(gyre_log(), g_trace_env ? OS_LOG_TYPE_DEFAULT : OS_LOG_TYPE_DEBUG, __VA_ARGS__)

namespace mapvs::ui {

namespace {
// process-wide, so the spike's choice survives closing and reopening the editor
std::atomic<int> g_focus_mode{int(kDefaultFocusMode)};
const char kStateKey = 0;           // associated-object key on the WKWebView
}

struct WebEditor::Impl {
    Callbacks cb;
    std::string format;
    NSView* container = nil;        // retained
    std::unique_ptr<choc::ui::WebView> web;
    NSView* wk = nil;               // the WKWebView (owned by `web`)

    // Mouse presses, as AppKit delivers them (#105 Live 12 smoke). The page's drags follow these rather than WebKit's
    // pointer state: a press in the web view tells the page first (gyre.nativePress), its release too
    // (gyre.nativeRelease), and an app-wide monitor catches a release that the host routed anywhere else.
    bool page_drag = false;                 // the page says a control drag is open (gyre_drag)
    bool native_down = false;               // a left press that began in the web view and has not been released
    std::uint64_t press_id = 0;
    id mouse_monitor = nil;                 // NSEvent local monitor (retained)
    double last_mouse = 0.0;                // when the web view last got a press, drag or release (s, monotonic)
    bool press_hw = false;                  // the hardware said the left button was down when the press began
    bool webkit_down = false;               // WebKit got a mouse-down and has not had its mouse-up
    NSPoint last_loc = NSZeroPoint;         // where WebKit last saw the mouse (window coordinates)
    void webkit_up();
    unsigned hw_buttons() const;
    void check_hardware_release();
    void native_press();
    void native_release(const char* how, bool lost = false);
    void on_app_mouse(NSEvent* e);
    /* #105 Live 12 AU P3 (27 Dec): a press the editor ended on a lost release (a plain move, the hardware fallback)
     * can still get one more edit from the page, for a move WebKit had already sent it (the page learns of the end a
     * moment later, on the same queue as that move). Those edits are void: the drag's gesture takes none until the page
     * ends it, and the end sends the host's value back to the page. */
    int dead_id = -1;                       // the gesture of such a press, until the page ends it
    int dead_dropped = 0;
    void js(const char* code) { if (web) web->evaluateJavascript(code); }

    /* Drag trace (#105 Live 12 P3; opt-in, GYRE_TRACE above). While a press is open, the log gets what reached the
     * editor and what the hardware said then: every press, the dragged events at the web view, the plain moves over it,
     * a fallback held off by a button the hardware says is down, and the timer not being serviced. Rate-limited per
     * press; nothing when no press is open. Main thread. */
    struct Trace { int n = 0; double t = 0.0; unsigned hw = ~0u; };
    Trace trace_dragged, trace_moved;
    bool trace_on = false;                  // the page is told when it changes (gyre.setTrace)
    double hold_next = 0.0;                 // the fallback's next "held off" line (once a second while held)
    int trace_keys = 0;                     // key events traced this press (a few)
    double last_tick = 0.0;
    // plain mouse moves over the web view (a tracking area of ours: WebKit takes them through its own, which no method
    // of ours sees). One while a press is open means its release was lost (wv_plain_move).
    id move_watch = nil;                    // the tracking area's owner (retained; forwards nothing)
    NSTrackingArea* move_area = nil;        // retained
    bool trace_due(Trace& t, unsigned hw);
    void trace_key(const char* where, NSEvent* e);
    void trace_event(const char* what, NSEvent* e, Trace& t);

    // key-focus state (main thread)
    FocusMode mode = kDefaultFocusMode;
    bool text_focus = false;
    NSResponder* saved_responder = nil;   // retained while the page has text focus
    std::uint64_t forwarded = 0, forwarded_sent = ~std::uint64_t(0);

    // host -> page (set_param: any thread; tick: main thread)
    std::atomic<double> norm[kMaxParams];
    std::atomic<std::uint32_t> dirty{0};
    dispatch_source_t timer = nullptr;
    std::uint64_t meter_window = 0;
    bool meters_resend = true;

    // gesture guard (main thread): the id of the one open edit gesture, or -1
    int open_id = -1;
    void g_begin(int id) {
        if (open_id == id) return;
        if (open_id >= 0) g_end(open_id);               // a lost end (e.g. a mouse-up the page never saw)
        open_id = id;
        GYRE_LOG("gesture begin %d", id);
        if (cb.begin_edit) cb.begin_edit(id);
    }
    void g_end(int id) {
        if (open_id != id) return;                      // stray end: nothing open on id
        if (dead_id == id) {
            if (dead_dropped) GYRE_LOG("%d late edit(s) of a drag whose press had ended dropped", dead_dropped);
            dead_id = -1;
            dead_dropped = 0;
        }
        open_id = -1;
        GYRE_LOG("gesture end %d", id);
        if (cb.end_edit) cb.end_edit(id);
        resync(id);
    }
    // the host's value of id goes to the page on the next tick: after every gesture the page shows what the host has
    // (it ignores host values for a control while dragging it, so one that came meanwhile, e.g. an undo, is not lost)
    void resync(int id) {
        if (!cb.get_norm || id < 0 || id >= int(kNumParams)) return;
        norm[id].store(cb.get_norm(id), std::memory_order_relaxed);
        dirty.fetch_or(1u << id, std::memory_order_release);
    }
    // Every tick: the host's current values, compared with the last the page was sent. A host may change a parameter
    // without telling the editor right away (an AU host calling AudioUnitSetParameter without a listener
    // notification; a deferred undo), and the page must still follow it.
    void poll_params();
    void g_set(int id, double n) {
        const bool wrap = open_id != id;                // an edit outside its gesture becomes a one-shot gesture
        if (wrap) g_begin(id);
        if (cb.perform_edit) cb.perform_edit(id, n);
        if (wrap) g_end(id);
    }
    void meters_json(std::string& js);

    bool at_least(FocusMode m) const { return int(mode) >= int(m); }
    void tick();
    void page_text_focus(bool focused);
    void lost_first_responder();
    void restore_responder();
};

// ---- the WKWebView methods (installed once on choc's class) ---------------------------------------------------

namespace {
WebEditor::Impl* state_of(id self) { return (WebEditor::Impl*)objc_getAssociatedObject(self, &kStateKey); }

Class g_wk_super = nil;             // WKWebView: the superclass of choc's class
IMP g_choc_key_equivalent = nullptr, g_choc_first_mouse = nullptr;

template <typename R, typename... A>
R call_super(id self, SEL sel, A... a) {
    return ((R(*)(id, SEL, A...))class_getMethodImplementation(g_wk_super, sel))(self, sel, a...);
}

bool forward_keys(WebEditor::Impl* s) { return s && s->at_least(FocusMode::kForward) && !s->text_focus; }
bool refuse_focus(WebEditor::Impl* s) { return s && s->at_least(FocusMode::kNonActivating) && !s->text_focus; }

void wv_keyDown(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self)) s->trace_key("key down at the web view", e);
    if (auto* s = state_of(self); forward_keys(s)) { ++s->forwarded; [[(NSView*)self nextResponder] keyDown:e]; return; }
    call_super<void>(self, sel, e);
}
void wv_keyUp(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self); forward_keys(s)) { ++s->forwarded; [[(NSView*)self nextResponder] keyUp:e]; return; }
    call_super<void>(self, sel, e);
}
void wv_flagsChanged(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self); forward_keys(s)) { [[(NSView*)self nextResponder] flagsChanged:e]; return; }
    call_super<void>(self, sel, e);
}
BOOL wv_performKeyEquivalent(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self); s && [e type] == NSEventTypeKeyDown) s->trace_key("key equivalent at the web view", e);
    if (forward_keys(state_of(self))) return NO;
    return ((BOOL(*)(id, SEL, NSEvent*))g_choc_key_equivalent)(self, sel, e);
}
BOOL wv_acceptsFirstMouse(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self); s && s->at_least(FocusMode::kNonActivating)) return YES;
    return ((BOOL(*)(id, SEL, NSEvent*))g_choc_first_mouse)(self, sel, e);
}
BOOL wv_acceptsFirstResponder(id self, SEL sel) {
    if (refuse_focus(state_of(self))) return NO;
    return call_super<BOOL>(self, sel);
}
BOOL wv_becomeFirstResponder(id self, SEL sel) {
    if (refuse_focus(state_of(self))) return NO;
    return call_super<BOOL>(self, sel);
}
/* #105 Bypass -> Drive and the Live 12 smoke (P3, P4): a control drag must not outlive the press that began it. A host
 * can keep a drag's mouse-up from the web view; the page then still holds the pointer (capture), and WebKit sends the
 * next moves and clicks to the captured control: Drive followed the pointer to Power, or to the menu bar, up to 8.00.
 * So every press in the web view tells the page before WebKit gets it (the JS goes first on the same IPC queue): any
 * drag still open ends, and the page knows a new press is down. Its release tells the page too. */
void wv_mouseDown(id self, SEL sel, NSEvent* e) {
    auto* s = state_of(self);
    if (s) {
        s->last_mouse = [NSDate timeIntervalSinceReferenceDate];
        s->native_press();                  // ends a press WebKit still thinks is down (webkit_up) first
        s->trace_event("press at the web view", e, s->trace_dragged);
    }
    call_super<void>(self, sel, e);
    if (s) {
        s->webkit_down = true;
        s->last_loc = [e locationInWindow];
    }
}
/* #105 Live 12 VST 3 P3 (24 Dec): after a release Live kept from the app (no event for it anywhere), Live went on
 * delivering mouse-dragged events to the web view, including the pointer's way up to Power; each was taken as the
 * drag, so Drive followed the pointer to its top, 8.00, before the next press ended the drag. They also kept the
 * hardware fallback from firing (it waits for 250 ms without mouse events). A dragged event while the hardware says
 * the left button is up is not a drag: it ends the page's drag and is not passed on. Only for a press the hardware
 * confirmed when it began (press_hw), so a source with no hardware state behind it is not cut short. */
void wv_mouseDragged(id self, SEL sel, NSEvent* e) {
    if (auto* s = state_of(self)) {
        s->trace_event("dragged event at the web view", e, s->trace_dragged);
        if (s->native_down && s->press_hw && (s->hw_buttons() & 1u) == 0) {
            s->native_release("drag event with the button up (hardware)");   // WebKit gets its mouse-up here
            return;
        }
        s->last_mouse = [NSDate timeIntervalSinceReferenceDate];
        s->last_loc = [e locationInWindow];
        // the page moves a control only on a move that WebKit got as a dragged event, announced here first (same IPC
        // queue, so the page has it before the move): a plain mouse move after a lost release never moves a control,
        // whatever the hardware state says and whichever tracking area AppKit serves first (gyre.js, makeDrag)
        if (s->native_down) s->js("window.gyre && gyre.nativeDragged && gyre.nativeDragged()");
    }
    call_super<void>(self, sel, e);
}
void wv_mouseUp(id self, SEL sel, NSEvent* e) {
    call_super<void>(self, sel, e);
    if (auto* s = state_of(self)) {
        s->webkit_down = false;
        s->last_mouse = [NSDate timeIntervalSinceReferenceDate];
        s->native_release("web view");
    }
}
BOOL wv_resignFirstResponder(id self, SEL sel) {
    const BOOL r = call_super<BOOL>(self, sel);
    if (r)
        if (auto* s = state_of(self)) s->lost_first_responder();
    return r;
}

/* #105 Live 12 VST 3 P3 (26 Dec trace): Live kept a drag's release from the app, and the hardware button state stayed
 * "down" (pressedMouseButtons, the CG HID and session states, the page's PointerEvent.buttons: all 1) for seconds
 * after it, so no hardware guard could end the drag; the move to Power came as a plain mouse move and dragged Drive to
 * 8.00. A plain mouse move (NSEventTypeMouseMoved) only comes with no button down: AppKit's event model has moves
 * between a mouse-up and the next mouse-down, and drags (LeftMouseDragged, sent to the view that got the mouse-down)
 * between them. So one over the web view while a press is open says its release was lost: the press ends here (the
 * page is told, WebKit gets its mouse-up). A move to where the pointer already was is not taken as one (nothing moved;
 * a stray one cannot cut a real drag short). */
void wv_plain_move(id self, SEL, NSEvent* e) {
    auto* s = state_of(self);
    if (!s) return;
    s->trace_event("plain mouse move over the web view", e, s->trace_moved);
    if ((s->native_down || s->page_drag) && !NSEqualPoints([e locationInWindow], s->last_loc))
        s->native_release("plain mouse move (no button is down)", true);
}
Class move_watch_class() {                  // one per binary: the name carries an address inside this image
    static Class cls = [] {
        char name[64];
        std::snprintf(name, sizeof name, "GyreMoveWatch_%p", (const void*)&kStateKey);
        Class c = objc_allocateClassPair([NSObject class], name, 0);
        class_addMethod(c, @selector(mouseMoved:), (IMP)wv_plain_move, "v@:@");
        objc_registerClassPair(c);
        return c;
    }();
    return cls;
}

const char* event_name(NSEventType t) {
    switch (t) {
        case NSEventTypeLeftMouseDown: return "LeftMouseDown";
        case NSEventTypeLeftMouseUp: return "LeftMouseUp";
        case NSEventTypeLeftMouseDragged: return "LeftMouseDragged";
        case NSEventTypeMouseMoved: return "MouseMoved";
        default: return "other";
    }
}

void install_methods(Class cls) {
    static Class done = nil;
    if (done == cls) return;
    done = cls;
    g_wk_super = class_getSuperclass(cls);
    // choc adds these two itself; keep its versions to call through
    g_choc_key_equivalent = class_getMethodImplementation(cls, @selector(performKeyEquivalent:));
    g_choc_first_mouse = class_getMethodImplementation(cls, @selector(acceptsFirstMouse:));
    auto put = [cls](SEL sel, IMP imp) {      // same type encoding as NSView's method
        class_replaceMethod(cls, sel, imp, method_getTypeEncoding(class_getInstanceMethod([NSView class], sel)));
    };
    put(@selector(performKeyEquivalent:), (IMP)wv_performKeyEquivalent);
    put(@selector(acceptsFirstMouse:), (IMP)wv_acceptsFirstMouse);
    put(@selector(keyDown:), (IMP)wv_keyDown);
    put(@selector(keyUp:), (IMP)wv_keyUp);
    put(@selector(flagsChanged:), (IMP)wv_flagsChanged);
    put(@selector(acceptsFirstResponder), (IMP)wv_acceptsFirstResponder);
    put(@selector(becomeFirstResponder), (IMP)wv_becomeFirstResponder);
    put(@selector(resignFirstResponder), (IMP)wv_resignFirstResponder);
    put(@selector(mouseDown:), (IMP)wv_mouseDown);
    put(@selector(mouseUp:), (IMP)wv_mouseUp);
    put(@selector(mouseDragged:), (IMP)wv_mouseDragged);
}

/* An integer argument in [lo, hi], checked before any conversion (PR #149 review): a NaN, an infinity, a fraction
 * (1.5 is not id 1), a value out of int's range or a non-number gives false. */
bool arg_int(const choc::value::ValueView& args, uint32_t i, int lo, int hi, int& out) {
    if (!args.isArray() || i >= args.size()) return false;
    const auto v = args[i];
    double d = 0.0;
    if (v.isInt()) d = double(v.get<std::int64_t>());
    else if (v.isFloat()) d = v.get<double>();
    else return false;
    if (!std::isfinite(d) || d != std::floor(d) || d < double(lo) || d > double(hi)) return false;
    out = int(d);
    return true;
}

double arg_number(const choc::value::ValueView& args, uint32_t i, double fallback) {
    if (!args.isArray() || i >= args.size()) return fallback;
    const auto v = args[i];
    if (v.isFloat() || v.isInt()) return v.get<double>();
    if (v.isBool()) return v.getBool() ? 1.0 : 0.0;
    return fallback;
}

std::optional<choc::ui::WebView::Options::Resource> fetch(const std::string& path) {
    const std::string p = path.empty() || path == "/" ? std::string("/index.html") : path;
    for (const Resource* r = kResources; r->path; ++r)
        if (p == r->path)
            return choc::ui::WebView::Options::Resource(std::string_view((const char*)r->data, r->size), r->mime);
    return std::nullopt;
}
}  // namespace

// ---- Impl ---------------------------------------------------------------------------------------------------

void WebEditor::Impl::tick() {
    const double now = [NSDate timeIntervalSinceReferenceDate];
    const bool tracing = g_trace_env || os_log_type_enabled(gyre_log(), OS_LOG_TYPE_DEBUG);
    if (tracing != trace_on) {
        trace_on = tracing;
        js(tracing ? "window.gyre && gyre.setTrace && gyre.setTrace(true)" : "window.gyre && gyre.setTrace && gyre.setTrace(false)");
    }
    if (trace_on && (native_down || page_drag) && last_tick > 0.0 && now - last_tick > 0.3)
        GYRE_TRACE("trace native: the editor's timer was not serviced for %.0f ms during press %llu",
                   (now - last_tick) * 1000.0, (unsigned long long)press_id);
    last_tick = now;
    check_hardware_release();
    poll_params();
    std::string js;
    const std::uint32_t d = dirty.exchange(0, std::memory_order_acquire);
    if (d) {
        js += "\"p\":[";
        bool first = true;
        for (int i = 0; i < kMaxParams; ++i) {
            if (!(d & (1u << i))) continue;
            char buf[64];
            std::snprintf(buf, sizeof buf, "%s[%d,%.17g]", first ? "" : ",", i, norm[i].load(std::memory_order_relaxed));
            js += buf;
            first = false;
        }
        js += "]";
    }
    if (forwarded != forwarded_sent) {
        forwarded_sent = forwarded;
        char buf[96];
        std::snprintf(buf, sizeof buf, "%s\"keys\":{\"forwarded\":%llu,\"mode\":%d,\"text\":%s}", js.empty() ? "" : ",",
                      (unsigned long long)forwarded, int(mode), text_focus ? "true" : "false");
        js += buf;
    }
    meters_json(js);
    if (js.empty() || !web) return;
    web->evaluateJavascript("window.gyre && gyre.onHost({" + js + "})");
}

unsigned WebEditor::Impl::hw_buttons() const {
    return unsigned([NSEvent pressedMouseButtons]);    // the window server's state, not the event stream's
}

// a key event while a press is open (the opt-in trace; the first 8 per press): where it was seen, and the press state
void WebEditor::Impl::trace_key(const char* where, NSEvent* e) {
    if (!trace_on || (!native_down && !page_drag) || trace_keys >= 8) return;
    ++trace_keys;
    GYRE_TRACE("trace native: %{public}s: key code %u, modifiers 0x%lx, repeat %d | press %llu open, page drag %d, %.0f ms "
               "after the last web-view mouse event | hardware now: pressedMouseButtons %lu, CG HID-state left %d",
               where, unsigned([e keyCode]), (unsigned long)([e modifierFlags] & NSEventModifierFlagDeviceIndependentFlagsMask),
               [e isARepeat] ? 1 : 0, (unsigned long long)press_id, page_drag ? 1 : 0,
               ([NSDate timeIntervalSinceReferenceDate] - last_mouse) * 1000.0, (unsigned long)hw_buttons(),
               int(CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonLeft)));
}

bool WebEditor::Impl::trace_due(Trace& t, unsigned hw) {
    const double now = [NSDate timeIntervalSinceReferenceDate];
    if (t.n >= 4 && hw == t.hw && now - t.t < 0.1) return false;   // the first 4, then on a change or every 100 ms
    ++t.n;
    t.t = now;
    t.hw = hw;
    return true;
}

void WebEditor::Impl::trace_event(const char* what, NSEvent* e, Trace& t) {
    if (!trace_on || (!native_down && !page_drag)) return;
    const unsigned hw = hw_buttons();
    if (!trace_due(t, hw)) return;
    const NSPoint p = [e locationInWindow];
    GYRE_TRACE("trace native: %{public}s: %{public}s (%lu) at %.0f,%.0f, %ld clicks | press %llu %{public}s, hardware down "
             "at the press %d, page drag %d, %.0f ms after the last web-view mouse event | hardware now: "
             "pressedMouseButtons %lu, CG HID-state left %d, CG session-state left %d",
             what, event_name([e type]), (unsigned long)[e type], p.x, p.y,
             (long)([e type] == NSEventTypeMouseMoved ? 0 : [e clickCount]), (unsigned long long)press_id,
             native_down ? "open" : "ended", press_hw ? 1 : 0, page_drag ? 1 : 0,
             ([NSDate timeIntervalSinceReferenceDate] - last_mouse) * 1000.0, (unsigned long)hw,
             int(CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonLeft)),
             int(CGEventSourceButtonState(kCGEventSourceStateCombinedSessionState, kCGMouseButtonLeft)));
}

/* A press the editor ended without WebKit seeing its release (the release went elsewhere, or nowhere): WebKit still
 * thinks the button is down, and would keep the pointer on the dragged control and drop the next press. Give it the
 * mouse-up at the last place it saw the mouse, as AppKit would have. (WebKit's own method, not our override.) */
void WebEditor::Impl::webkit_up() {
    if (!webkit_down) return;
    webkit_down = false;
    NSWindow* w = [wk window];
    if (!w) return;
    NSEvent* up = [NSEvent mouseEventWithType:NSEventTypeLeftMouseUp location:last_loc modifierFlags:0
                                    timestamp:[[NSProcessInfo processInfo] systemUptime] windowNumber:[w windowNumber]
                                      context:nil eventNumber:0 clickCount:1 pressure:0.0f];
    call_super<void>(wk, @selector(mouseUp:), up);
}

void WebEditor::Impl::native_press() {
    webkit_up();                            // a press while WebKit thinks one is still down: its release was lost
    press_hw = (hw_buttons() & 1u) != 0;    // the page trusts PointerEvent.buttons only for such a press
    trace_dragged = Trace{};
    trace_moved = Trace{};
    hold_next = 0.0;
    trace_keys = 0;
    if (native_down || page_drag) GYRE_LOG("press while %{public}s: the last release was lost; drag ended",
                                           native_down ? "pressed" : "dragging");
    native_down = true;
    page_drag = false;
    ++press_id;
    char buf[112];
    std::snprintf(buf, sizeof buf, "window.gyre && gyre.nativePress && gyre.nativePress(%llu, %d)",
                  (unsigned long long)press_id, press_hw ? 1 : 0);
    js(buf);
}

void WebEditor::Impl::native_release(const char* how, bool lost) {
    if (std::strcmp(how, "web view") != 0) webkit_up();
    if (!native_down && !page_drag) return;
    if (lost && page_drag && open_id >= 0) dead_id = open_id;   // its late edits are void (dead_id)
    // a normal release in the web view is not news; any other way of ending a drag is what a host test needs to see
    if (page_drag && std::strcmp(how, "web view") != 0) GYRE_LOG("release (%{public}s) ends the page's drag", how);
    native_down = false;
    page_drag = false;
    js("window.gyre && gyre.nativeRelease && gyre.nativeRelease()");
}

// The app's own left-button events (a local monitor: it sees what -[NSApplication sendEvent:] dispatches, whichever
// window or view the host sends it to). Returns nothing: the event goes on unchanged.
void WebEditor::Impl::on_app_mouse(NSEvent* e) {
    const NSEventType t = [e type];
    if (t == NSEventTypeKeyDown) { trace_key("key down dispatched by the app", e); return; }
    if (t == NSEventTypeLeftMouseUp) {
        if (native_down || page_drag) native_release("app");
    } else if (t == NSEventTypeLeftMouseDown && (native_down || page_drag)) {
        // a press outside the web view (another window, the host's part of this one): the earlier one is over
        NSView* hit = nil;
        if ([e window] == [wk window] && [wk window]) hit = [wk hitTest:[[wk superview] convertPoint:[e locationInWindow] fromView:nil]];
        if (!hit) native_release("press elsewhere");
    }
}

/* The last resort, for a release that reached neither the web view nor the app (so no event says it): if a press or a
 * drag still looks open, no mouse event has come for 250 ms and the hardware says the left button is up, it is over.
 * A real drag held still keeps the button down, so it is not ended. It runs on the main queue, which Live 12 did not
 * service while it tracked a press (24 Dec, VST 3 P3); so the page also ends a drag on a move that comes with the
 * button up (gyre.js, held: the press's hardware flag, below). */
void WebEditor::Impl::check_hardware_release() {
    if (!native_down && !page_drag) return;
    if ([NSDate timeIntervalSinceReferenceDate] - last_mouse < 0.25) return;
    if ((hw_buttons() & 1u) == 0) native_release("button up (hardware)", true);
    else if (trace_on && [NSDate timeIntervalSinceReferenceDate] >= hold_next) {
        // once a second while held (#105 Live 12 VST 3 P4, 28 Dec: a press held off for 152 s): whether the HID system
        // saw any left-button release after the press (seconds since its last up and down) although its state says down
        hold_next = [NSDate timeIntervalSinceReferenceDate] + 1.0;
        GYRE_TRACE("trace native: fallback held off: no web-view mouse event for %.0f ms during press %llu, but the "
                   "hardware says the left button is down (pressedMouseButtons %lu, CG HID-state left %d, CG "
                   "session-state left %d; HID last left up %.3f s ago, last left down %.3f s ago; session last left "
                   "up %.3f s ago, last left down %.3f s ago)",
                   ([NSDate timeIntervalSinceReferenceDate] - last_mouse) * 1000.0, (unsigned long long)press_id,
                   (unsigned long)hw_buttons(),
                   int(CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonLeft)),
                   int(CGEventSourceButtonState(kCGEventSourceStateCombinedSessionState, kCGMouseButtonLeft)),
                   CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateHIDSystemState, kCGEventLeftMouseUp),
                   CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateHIDSystemState, kCGEventLeftMouseDown),
                   CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGEventLeftMouseUp),
                   CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGEventLeftMouseDown));
    }
}

void WebEditor::Impl::poll_params() {
    if (!cb.get_norm) return;
    for (int i = 0; i < int(kNumParams) && i < kMaxParams; ++i) {
        const double v = cb.get_norm(i);
        if (!std::isfinite(v)) continue;
        if (v != norm[i].load(std::memory_order_relaxed)) {
            norm[i].store(v, std::memory_order_relaxed);
            dirty.fetch_or(1u << i, std::memory_order_release);
        }
    }
}

void WebEditor::Impl::meters_json(std::string& js) {
    Meters m;
    if (!cb.poll_meters || !cb.poll_meters(m)) return;
    if (m.window == meter_window && !meters_resend) return;
    meter_window = m.window;
    meters_resend = false;
    auto f = [](double v) { return std::isfinite(v) ? v : 0.0; };   // NaN / inf never reach the JSON
    char buf[1024];
    std::snprintf(buf, sizeof buf,
                  "%s\"m\":{\"w\":%llu,\"pk\":[%.6g,%.6g],\"rms\":[%.6g,%.6g],\"in\":[%.6g,%.6g],\"inr\":[%.6g,%.6g],"
                  "\"s\":{\"samples\":%llu,\"it\":%llu,\"max\":%d,\"nc\":%llu,\"rs\":%llu,\"ol\":%llu,"
                  "\"rec\":%llu,\"nfi\":%llu,\"nfo\":%llu},"
                  "\"a\":{\"valve\":%d,\"quality\":%d,\"mode\":%d,\"bias6\":%.6g,\"exp\":%d,\"lat\":%d,"
                  "\"fs\":%.9g},\"run\":%d}",
                  js.empty() ? "" : ",", (unsigned long long)m.window, f(m.peak[0]), f(m.peak[1]), f(m.rms[0]),
                  f(m.rms[1]), f(m.in_peak[0]), f(m.in_peak[1]), f(m.in_rms[0]), f(m.in_rms[1]), (unsigned long long)m.samples,
                  (unsigned long long)m.iterations, int(m.max_iterations), (unsigned long long)m.nonconverged,
                  (unsigned long long)m.restarted, (unsigned long long)m.out_of_law, (unsigned long long)m.recoveries,
                  (unsigned long long)m.nonfinite_in, (unsigned long long)m.nonfinite_out, int(m.valve), int(m.quality),
                  int(m.mode6), f(m.bias6), int(m.experimental), int(m.latency), f(m.fs), int(m.running));
    js += buf;
}

void WebEditor::Impl::page_text_focus(bool focused) {
    if (focused == text_focus) return;
    text_focus = focused;
    forwarded_sent = ~std::uint64_t(0);     // report the new state on the next tick
    if (!at_least(FocusMode::kTextFocus)) return;
    NSWindow* w = [wk window];
    if (!w) return;
    if (focused) {
        NSResponder* prev = [w firstResponder];
        if (prev != wk) {
            [saved_responder release];
            saved_responder = [prev retain];
            [w makeFirstResponder:wk];
        }
    } else if ([w firstResponder] == wk) {
        restore_responder();
    }
}

void WebEditor::Impl::restore_responder() {
    NSWindow* w = [wk window];
    NSResponder* to = saved_responder;
    // only a view still in this window (or the window itself) gets first responder back
    if (to && [to isKindOfClass:[NSView class]] && [(NSView*)to window] != w) to = nil;
    if (to && [to isKindOfClass:[NSWindow class]] && to != w) to = nil;
    if (w) [w makeFirstResponder:to];         // nil: the window itself
    [saved_responder release];
    saved_responder = nil;
}

void WebEditor::Impl::lost_first_responder() {
    // the user clicked elsewhere in the window (or the host moved focus): drop the page's text focus too
    if (!text_focus) return;
    text_focus = false;
    forwarded_sent = ~std::uint64_t(0);
    [saved_responder release];
    saved_responder = nil;
    if (web) web->evaluateJavascript("window.gyre && gyre.blurText && gyre.blurText()");
}

// ---- WebEditor ----------------------------------------------------------------------------------------------

WebEditor::WebEditor(Callbacks cb, int w, int h, const char* format) : impl_(std::make_unique<Impl>()) {
    Impl& s = *impl_;
    s.cb = std::move(cb);
    s.format = format ? format : "";
    s.mode = FocusMode(g_focus_mode.load(std::memory_order_relaxed));
    for (auto& n : s.norm) n.store(0.0, std::memory_order_relaxed);

    s.container = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, w, h)];
    [s.container setWantsLayer:YES];
    // the plate colour under the page, so opening does not flash white before the first paint
    s.container.layer.backgroundColor = [[NSColor colorWithCalibratedRed:0.07 green:0.07 blue:0.075 alpha:1] CGColor];

    choc::ui::WebView::Options opt;
    opt.acceptsFirstMouseClick = true;
    opt.transparentBackground = true;
    opt.enableDebugMode = true;     // v0.1 test builds: right-click > Inspect Element (Safari's inspector)
    opt.customSchemeURI = "gyre://ui/";
    opt.fetchResource = fetch;
    // the page never navigates away from its own resources
    opt.shouldAllowRequest = [](const choc::ui::WebView::Options::Request& r) {
        return r.uri.rfind("gyre://", 0) == 0;
    };
    s.web = std::make_unique<choc::ui::WebView>(opt);
    s.wk = (NSView*)s.web->getViewHandle();
    if (!s.wk) return;              // loadedOK() false: an empty plate
    install_methods([s.wk class]);
    objc_setAssociatedObject(s.wk, &kStateKey, (id)&s, OBJC_ASSOCIATION_ASSIGN);
    [s.wk setFrame:[s.container bounds]];
    [s.wk setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
    [s.container addSubview:s.wk];

    Impl* sp = &s;
    s.web->addInitScript("window.gyreHostFormat = \"" + s.format + "\"; window.gyreTable = " + params_json() + ";");
    // ids the plugin has (map_params.h), as integers; anything else from the page (a fraction, NaN, inf, a string, an
    // unknown id) is dropped before any conversion
    constexpr int kLastId = int(kNumParams) - 1 < kMaxParams - 1 ? int(kNumParams) - 1 : kMaxParams - 1;
    s.web->bind("gyre_begin", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int id = 0;
        if (!arg_int(a, 0, 0, kLastId, id)) return {};
        if (id == sp->dead_id) sp->g_end(id);           // a new gesture on it: the void one is over
        sp->g_begin(id);
        return {};
    });
    s.web->bind("gyre_set", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int id = 0;
        const double n = arg_number(a, 1, -1.0);
        if (!arg_int(a, 0, 0, kLastId, id) || !(n >= 0.0 && n <= 1.0)) return {};   // NaN / out-of-range values too
        if (id == sp->dead_id) { ++sp->dead_dropped; return {}; }   // a move of a press that had already ended
        sp->g_set(id, n);
        return {};
    });
    s.web->bind("gyre_end", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int id = 0;
        if (arg_int(a, 0, 0, kLastId, id)) sp->g_end(id);
        return {};
    });
    // a factory preset (#144, map_presets.h): the format's own preset mechanism, after any open gesture ends
    s.web->bind("gyre_preset", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int i = 0;
        if (!arg_int(a, 0, 0, kNumPresets - 1, i)) return {};
        if (sp->open_id >= 0) sp->g_end(sp->open_id);
        GYRE_LOG("preset %d", i);
        if (sp->cb.select_preset) sp->cb.select_preset(i);
        return {};
    });
    s.web->bind("gyre_ready", [sp](const choc::value::ValueView&) -> choc::value::Value {
        if (sp->open_id >= 0) sp->g_end(sp->open_id);   // a reloaded page cannot end what the old one began
        if (sp->cb.get_norm)
            for (int i = 0; i < kMaxParams; ++i) sp->norm[i].store(sp->cb.get_norm(i), std::memory_order_relaxed);
        sp->dirty.fetch_or(~0u, std::memory_order_release);
        sp->forwarded_sent = ~std::uint64_t(0);
        sp->meters_resend = true;
        sp->trace_on = false;                       // the next tick tells the (new) page whether to trace
        return {};
    });
    s.web->bind("gyre_drag", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int on = 0;
        if (arg_int(a, 0, 0, 1, on)) {
            sp->page_drag = on == 1;
            // the page opened a drag but no press is down any more (its release was handled first): end it now
            if (on == 1 && !sp->native_down) sp->native_release("drag without a press");
        }
        return {};
    });
    s.web->bind("gyre_log", [](const choc::value::ValueView& a) -> choc::value::Value {   // page-side diagnostics
        if (a.isArray() && a.size() > 0 && a[0].isString()) {
            const std::string m(a[0].getString());
            GYRE_LOG("page: %{public}s", m.substr(0, 200).c_str());
        }
        return {};
    });
    s.web->bind("gyre_trace", [sp](const choc::value::ValueView& a) -> choc::value::Value {   // the page's drag trace
        if (sp->trace_on && a.isArray() && a.size() > 0 && a[0].isString()) {   // the page traces only open drags
            const std::string m(a[0].getString());
            GYRE_TRACE("trace page: %{public}s | native now: press %llu %{public}s, hardware down at the press %d, "
                     "%.0f ms after the last web-view mouse event, pressedMouseButtons %lu, CG HID-state left %d, CG "
                     "session-state left %d",
                     m.substr(0, 240).c_str(), (unsigned long long)sp->press_id, sp->native_down ? "open" : "ended",
                     sp->press_hw ? 1 : 0, ([NSDate timeIntervalSinceReferenceDate] - sp->last_mouse) * 1000.0,
                     (unsigned long)sp->hw_buttons(),
                     int(CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonLeft)),
                     int(CGEventSourceButtonState(kCGEventSourceStateCombinedSessionState, kCGMouseButtonLeft)));
        }
        return {};
    });
    s.web->bind("gyre_uiState", [sp](const choc::value::ValueView&) -> choc::value::Value {
        return choc::value::Value(sp->cb.get_ui_state ? sp->cb.get_ui_state() : std::string());
    });
    s.web->bind("gyre_setUiState", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        if (a.isArray() && a.size() > 0 && a[0].isString() && sp->cb.set_ui_state) {
            const auto v = a[0].getString();
            if (v.size() <= 65536) sp->cb.set_ui_state(std::string(v));
        }
        return {};
    });
    s.web->bind("gyre_textFocus", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int on = 0;
        if (arg_int(a, 0, 0, 1, on)) sp->page_text_focus(on == 1);
        return {};
    });
    s.web->bind("gyre_focusMode", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int m = 0;
        if (!arg_int(a, 0, 0, 3, m)) return {};
        if (sp->text_focus && sp->at_least(FocusMode::kTextFocus) && FocusMode(m) < FocusMode::kTextFocus)
            sp->restore_responder();
        sp->mode = FocusMode(m);
        g_focus_mode.store(m, std::memory_order_relaxed);
        sp->forwarded_sent = ~std::uint64_t(0);
        return {};
    });
    s.web->bind("gyre_resize", [sp](const choc::value::ValueView& a) -> choc::value::Value {
        int rw = 0, rh = 0;
        if (!arg_int(a, 0, 100, 4000, rw) || !arg_int(a, 1, 100, 4000, rh)) return choc::value::Value(false);
        return choc::value::Value(sp->cb.request_resize ? sp->cb.request_resize(rw, rh) : false);
    });

    // plain moves over the web view, whatever the window's state (wv_plain_move; WebKit keeps its own areas)
    s.move_watch = [[move_watch_class() alloc] init];
    objc_setAssociatedObject(s.move_watch, &kStateKey, (id)sp, OBJC_ASSOCIATION_ASSIGN);
    s.move_area = [[NSTrackingArea alloc] initWithRect:NSZeroRect
                                               options:NSTrackingMouseMoved | NSTrackingActiveAlways | NSTrackingInVisibleRect
                                                 owner:s.move_watch userInfo:nil];
    [s.wk addTrackingArea:s.move_area];

    // (key downs: only for the opt-in trace, trace_key; returned unchanged like every event here)
    s.mouse_monitor = [[NSEvent addLocalMonitorForEventsMatchingMask:(NSEventMaskLeftMouseDown | NSEventMaskLeftMouseUp |
                                                                      NSEventMaskKeyDown)
                                                             handler:^NSEvent*(NSEvent* e) {
                                                                 sp->on_app_mouse(e);
                                                                 return e;
                                                             }] retain];

    // ~30 Hz: host -> page. The main queue also runs during mouse tracking, so drags keep updating.
    s.timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    dispatch_source_set_timer(s.timer, dispatch_time(DISPATCH_TIME_NOW, 33 * NSEC_PER_MSEC), 33 * NSEC_PER_MSEC,
                              5 * NSEC_PER_MSEC);
    dispatch_source_set_event_handler(s.timer, ^{ sp->tick(); });
    dispatch_resume(s.timer);
}

WebEditor::~WebEditor() {
    Impl& s = *impl_;
    if (s.mouse_monitor) {
        [NSEvent removeMonitor:s.mouse_monitor];    // before anything it points at goes
        [s.mouse_monitor release];
        s.mouse_monitor = nil;
    }
    if (s.move_area) {
        if (s.wk) [s.wk removeTrackingArea:s.move_area];
        [s.move_area release];
        s.move_area = nil;
    }
    if (s.move_watch) {
        objc_setAssociatedObject(s.move_watch, &kStateKey, nil, OBJC_ASSOCIATION_ASSIGN);
        [s.move_watch release];
        s.move_watch = nil;
    }
    if (s.open_id >= 0) s.g_end(s.open_id);         // the host never keeps a gesture from a closed editor
    if (s.timer) {
        dispatch_source_cancel(s.timer);    // main thread: no handler is running, and none starts after this
        dispatch_release(s.timer);
    }
    if (s.wk) {
        if (s.text_focus) {
            NSWindow* w = [s.wk window];
            if (w && [w firstResponder] == s.wk) [w makeFirstResponder:nil];
        }
        objc_setAssociatedObject(s.wk, &kStateKey, nil, OBJC_ASSOCIATION_ASSIGN);
        [s.wk removeFromSuperview];
    }
    [s.saved_responder release];
    s.web.reset();
    [s.container removeFromSuperview];
    [s.container release];
}

void* WebEditor::view() const { return (void*)impl_->container; }

void WebEditor::attach(void* parent) {
    NSView* p = (NSView*)parent;
    [impl_->container setFrameOrigin:NSZeroPoint];
    [p addSubview:impl_->container];
}

void WebEditor::set_size(int w, int h) { [impl_->container setFrameSize:NSMakeSize(w, h)]; }

void WebEditor::set_param(int id, double norm) noexcept {
    if (id < 0 || id >= kMaxParams) return;
    norm = std::isfinite(norm) ? (norm < 0.0 ? 0.0 : (norm > 1.0 ? 1.0 : norm)) : 0.0;   // NaN / Inf never reach JSON
    impl_->norm[id].store(norm, std::memory_order_relaxed);
    impl_->dirty.fetch_or(1u << id, std::memory_order_release);
}

}  // namespace mapvs::ui
