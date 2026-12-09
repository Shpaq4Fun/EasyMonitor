# EasyMonitor 🎧📊

**EasyMonitor** is an advanced, Android-based digital signal processing (DSP) and acoustic vibration monitoring application. It combines native **Kotlin + Jetpack Compose Material 3** UI with an embedded **Python DSP Engine** (powered by [Chaquopy](https://chaquo.com/chaquopy/)), enabling both real-time streaming spectrum diagnostics and advanced offline time-frequency distributions directly on mobile devices.

---

## 🚀 Key Features

### 1. 🔴 Online / Live Streaming Mode

- **Live envelope spectrum.** A Hilbert transform and real FFT reveal periodic modulation and impacts. The chart updates once per analysis window.
- **Spectral averaging and peak markers.** The app averages the last three spectra by default and labels up to five peaks. The averaging count, peak count, and displayed frequency range are configurable.
- Live mode keeps recent display data and tracks elapsed time without saving the session audio.

### 2. 🔵 Offline / Post-Recording Mode

Record from the microphone or import an audio file. Imported recordings are analyzed at their decoded sample rate.

- **STFT spectrogram.** Uses Hann windowing and logarithmic dB color scaling.
- **Reassigned spectrogram.** Uses Gaussian analysis windows and the Auger–Flandrin reassignment method to sharpen time-frequency localization. Both spectrograms use NumPy sliding-window views, and the reassigned method reuses one view for all three transforms.
- **SPWVD (Smoothed Pseudo Wigner–Ville Distribution).** Smooths in time and frequency to reduce cross-term interference. It analyzes up to the first two seconds and downsamples toward the configured target length.
- **CSC (Cyclic Spectral Coherence).** Maps carrier frequency against cyclic frequency using memory-bounded FFT batches. It analyzes up to the first three seconds and requires at least one full window.

### 3. 🛠 Recording & Analysis Management

- Keep multiple recordings in memory during the app session and re-run analysis with different methods or settings.
- Pan and zoom PNG heatmaps rendered by the Python DSP engine. The app decodes them off the UI thread.
- View recording duration, RMS amplitude, peak amplitude, dominant frequency, and processing time.

---

## 🏗 System Architecture

```
                                  ┌───────────────────────────────────┐
                                  │       AudioCaptureManager         │
                                  │   (AudioRecord PCM Stream / Flow) │
                                  └─────────────────┬─────────────────┘
                                                    │
                                                    ▼
                                  ┌───────────────────────────────────┐
                                  │          MainViewModel            │
                                  │  (Kotlin Coroutines & Flow State) │
                                  └─────────┬───────────────┬─────────┘
                                            │               │
                        ┌───────────────────┘               └──────────────────┐
                        ▼                                                      ▼
        ┌───────────────────────────────┐                      ┌───────────────────────────────┐
        │       Jetpack Compose UI      │                      │     PythonBridge (Chaquopy)   │
        │   - HomeScreen / Canvas       │                      │   - Java-Python JNI interface │
        │   - Settings & status badges  │                      └───────────────┬───────────────┘
        │   - Interactive Zoomable View │                                      │
        └───────────────────────────────┘                                      ▼
                                                               ┌───────────────────────────────┐
                                                               │         dsp_engine.py         │
                                                               │  - NumPy signal processing    │
                                                               │  - STFT / Reassigned Spec     │
                                                               │  - CSC & SPWVD                │
                                                               │  - PNG heatmap rendering      │
                                                               └───────────────────────────────┘
```

---

## ⚙️ Configurable Parameters

| Parameter | Options / Range | Description |
| :--- | :--- | :--- |
| **Sample Rate** | 8, 16, 22.05, 44.1, or 48 kHz | Microphone sample rate. Defaults to 44.1 kHz. |
| **Online Window Length** | 0.5, 1, 1.5, or 2 s | Defaults to 0.5 s. The sample count follows the sample rate. |
| **Offline Window Length** | 128, 256, 512, 1024, or 2048 samples | Defaults to 512 samples. |
| **Offline Hop Size** | 64, 128, 256, 512, or 1024 samples, subject to the selected window length | Selecting a window resets the hop to half its length. The hop controls the frame stride for STFT, reassigned spectrograms, and CSC. |
| **Microphone Gain** | 0.5× to 5× | Software amplification applied during capture. |
| **Envelope Frequency Limit** | 10 Hz or higher | Live display cutoff. Defaults to 300 Hz. |
| **Envelope Average Count** | 1 frame or more | Defaults to 3 frames, spanning 1.5–6 seconds at the available window lengths. |
| **Peak Markers** | 1 to 5 | Number of strongest peaks to label. Defaults to 3. |
| **CSC Alpha Max** | 1 Hz or higher | Upper cyclic frequency to analyze. Defaults to 150 Hz. |
| **SPWVD Target Length** | 1 sample or more | Target sample count after downsampling. Defaults to 5,000. |

---

## 📦 Tech Stack & Dependencies

- Android API 28 minimum, with compile and target SDK 37. The APK includes native Python libraries for `arm64-v8a`.
- Kotlin and Jetpack Compose Material 3. Versions are defined in [the Gradle version catalog](gradle/libs.versions.toml).
- [Chaquopy](https://chaquo.com/chaquopy/) embeds Python 3.12 and packages `numpy<2.0.0`.

---

## 🔧 Building & Setup

### Prerequisites

- Android Studio with Android SDK Platform 37 installed.
- JDK 25 for the [Gradle daemon](gradle/gradle-daemon-jvm.properties).
- Python 3.12 on the build machine. If Chaquopy cannot find it on `PATH`, add `chaquopy.buildPython=/absolute/path/to/python3.12` to the project's `local.properties`. With uv, get the path using `uv python find 3.12`.
- An Android 9.0 (API 28) or newer device or emulator that supports `arm64-v8a`. Enable microphone input for capture.

### Build Instructions

1. Clone the repository and open it in Android Studio.

   ```bash
   git clone https://github.com/Shpaq4Fun/EasyMonitor.git
   cd EasyMonitor
   ```

2. Sync Gradle to download the Android and Python dependencies.
3. Select a device and click **Run** in Android Studio, or assemble the debug APK on Linux or macOS with:

   ```bash
   bash gradlew :app:assembleDebug
   ```

   The APK is written to `app/build/outputs/apk/debug/app-debug.apk`.
