/* map_meters.h -- the meter snapshot the engine publishes for the editor (#105), and how the VST 3 wrapper sends it.
 *
 * The audio thread fills one Meters per window of about 1/30 s (Engine::publish_meters, map_engine.cpp) and any thread
 * reads it lock-free (Engine::read_meters). The editor gets it:
 *   AU     the view reads the custom property kAUPropertyMeters (a Meters by value; GyreAU::GetProperty)
 *   VST 3  the processor writes each new window as read-only, hidden output parameters (kMeterParamBase...), which
 *          the host delivers to the controller (ProcessData::outputParameterChanges -> setParamNormalized); the
 *          controller decodes them back into a Meters. Levels go as dB, counters through a log map that a double
 *          carries exactly (decode_count(encode_count(n)) == n for n < 2^40).
 */
#ifndef MAP_METERS_H
#define MAP_METERS_H

#include <cmath>
#include <cstdint>

namespace mapvs {

// One window of the host-rate signal and the running stage's counters. Trivially copyable, a multiple of 8 bytes.
struct Meters {
    std::uint64_t window = 0;           // publication number: rises by one per snapshot for the engine's whole life,
                                        // across release() / prepare(), so a reader never mistakes an old one for new
                                        // (0: nothing published yet)
    std::uint64_t samples = 0;          // solver: internal-rate samples solved, both channels, since the stage's reset
    std::uint64_t iterations = 0;       // ... Newton iterations, summed
    std::uint64_t nonconverged = 0;     // ... samples that kept a best iterate
    std::uint64_t restarted = 0;        // ... samples whose first start failed (6AS6 grid path; 0 on the 12AX7)
    std::uint64_t out_of_law = 0;       // ... internal samples outside the law in force (6AS6; 0 on the 12AX7)
    std::uint64_t recoveries = 0;       // ... samples whose state went non-finite and was reset
    std::uint64_t nonfinite_in = 0;     // ... input samples that were NaN / inf after the drive gain (replaced by 0)
    std::uint64_t nonfinite_out = 0;    // ... output samples that overflowed (0 written)
    double fs = 0.0;                    // host sample rate
    double bias6 = 0.0;                 // the running 6AS6 voice's bias, mA (0 on the 12AX7 path)
    float peak[2] = {0, 0};             // output: max |sample| over the window, full scale = 1
    float rms[2] = {0, 0};              // output: RMS over the window
    float in_peak[2] = {0, 0};          // input: max |sample| over the window (non-finite samples count as 0)
    float in_rms[2] = {0, 0};           // input: RMS over the window (non-finite samples count as 0)
    std::int32_t max_iterations = 0;    // solver: most Newton iterations of one sample, both channels
    std::int32_t valve = 0, quality = 0, mode6 = 0, latency = 0, channels = 0;
    std::int32_t experimental = 0;      // the running 6AS6 voice is outside the supported envelope (P2)
    std::int32_t running = 0;           // 1: a window of audio; 0: the engine was released (levels 0; the solver
                                        // counters and the configuration are the last known)
};
static_assert(sizeof(Meters) % sizeof(std::uint64_t) == 0, "Meters is copied as 64-bit words");

// AU custom properties (global scope), 64000 and above per Apple's range for custom properties
inline constexpr std::uint32_t kAUPropertyMeters = 64105;    // read: one Meters (kAudioUnitErr_CannotDoInCurrentContext
                                                             // until the first window)
inline constexpr std::uint32_t kAUPropertyUIState = 64106;   // read / write: the editor's UI state, UTF-8 bytes

// ---- VST 3 output parameters (read-only, hidden, not automatable, not saved) ---------------------------------------
enum MeterParam : std::uint32_t {
    kMeterParamBase = 100,
    kMeterPeakL = kMeterParamBase, kMeterPeakR, kMeterRmsL, kMeterRmsR, kMeterInPeakL, kMeterInPeakR, kMeterInRmsL,
    kMeterInRmsR,
    kMeterSamples, kMeterIterations, kMeterMaxIterations, kMeterNonconverged, kMeterRestarted, kMeterOutOfLaw,
    kMeterRecoveries, kMeterNonfiniteIn, kMeterNonfiniteOut, kMeterState, kMeterBias6, kMeterWindow, kMeterLatency,
    kMeterFs, kMeterRunning, kMeterParamEnd
};
inline constexpr int kNumMeterParams = int(kMeterParamEnd - kMeterParamBase);

// level: dBFS in [-120, +24] -> [0, 1]; 0 (silence) and anything below -120 dB -> 0
inline constexpr double kMeterDbMin = -120.0, kMeterDbMax = 24.0;
inline double encode_level(double lin) {
    if (!(lin > 0.0)) return 0.0;
    const double db = 20.0 * std::log10(lin);
    if (!(db > kMeterDbMin)) return 0.0;
    return db >= kMeterDbMax ? 1.0 : (db - kMeterDbMin) / (kMeterDbMax - kMeterDbMin);
}
inline double decode_level(double n) {
    if (!(n > 0.0)) return 0.0;
    return std::pow(10.0, (kMeterDbMin + (n > 1.0 ? 1.0 : n) * (kMeterDbMax - kMeterDbMin)) / 20.0);
}
// count: n -> log2(1 + n) / 64; exact round trip for the counts a session reaches
inline double encode_count(std::uint64_t n) { return std::log2(1.0 + double(n)) / 64.0; }
inline std::uint64_t decode_count(double v) {
    if (!(v > 0.0)) return 0;
    if (v > 1.0) v = 1.0;
    const double n = std::exp2(v * 64.0) - 1.0;
    return n >= 1.8e19 ? ~std::uint64_t(0) : std::uint64_t(std::llround(n));
}
// the active configuration in one value: valve + 2 quality + 6 mode + 18 experimental, / 63
inline double encode_state(const Meters& m) {
    const int code = (m.valve & 1) + 2 * (m.quality % 3) + 6 * (m.mode6 % 3) + 18 * (m.experimental ? 1 : 0);
    return double(code) / 63.0;
}
inline void decode_state(double v, Meters& m) {
    const int code = int(std::lround((v > 0.0 ? (v > 1.0 ? 1.0 : v) : 0.0) * 63.0));
    m.valve = code % 2;
    m.quality = (code / 2) % 3;
    m.mode6 = (code / 6) % 3;
    m.experimental = (code / 18) % 2;
}

}  // namespace mapvs
#endif
