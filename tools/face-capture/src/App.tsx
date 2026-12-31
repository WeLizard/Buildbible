import React, { useState, useEffect, useRef, useCallback } from 'react';
import { FaceTracker, type FaceTrackerFrame, type TrackingEngineMode } from './services/faceTracker';
import { arkit52ToOpenXr68, OPENXR_IDX } from './services/openxrShapes';
import { NetworkBridge, type RecordedFrame, type BridgeSettings } from './services/networkBridge';
import { loadPresets, getActivePresetId } from './services/networkPresets';
import { MocapCamera } from './components/MocapCamera';
import { AvatarHeadViewport } from './components/AvatarHeadViewport';
import { GnmModelBar } from './components/GnmModelBar';
import { BlendshapesPanel } from './components/BlendshapesPanel';
import { OpticalMapsPanel, type CameraOverlayMapOption } from './components/OpticalMapsPanel';
import { HeadPoseVisualizer } from './components/HeadPoseVisualizer';
import { NetworkSettingsModal } from './components/NetworkSettingsModal';
import { BlenderGuideModal } from './components/BlenderGuideModal';
import { PythonBridgeDrawer } from './components/PythonBridgeDrawer';
import { RecordingDrawer, TakeFooter } from './components/RecordingDrawer';
import { NetworkJitterGraph } from './components/NetworkJitterGraph';
import {
  Radio,
  Settings,
  BookOpen,
  Terminal,
  Circle, Crosshair, Cpu, Square,
  LineChart,
  AlertTriangle,
  RefreshCw,
  X,
} from 'lucide-react';

export default function App() {
  const [tracker] = useState(() => new FaceTracker());
  const [bridge] = useState(() => new NetworkBridge());

  // App States
  const [isModelLoading, setIsModelLoading] = useState(false);
  const [loadingStatus, setLoadingStatus] = useState('Загрузка MediaPipe Vision...');
  const [modelError, setModelError] = useState<string | null>(null);
  const [showModelErrorModal, setShowModelErrorModal] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [currentFrame, setCurrentFrame] = useState<FaceTrackerFrame>({
    timestamp: 0,
    weights: new Array(52).fill(0),
    openxrWeights: new Array(68).fill(0),
    rotation: [0, 0, 0],
    engine: 'mediapipe',
    tongueMetrics: { out: 0, left: 0, right: 0, up: 0, down: 0, confidence: 0, source: 'none' },
    hasFace: false,
  });

  const [engineMode, setEngineMode] = useState<TrackingEngineMode>(tracker.config.engineMode);
  const [mirror, setMirror] = useState(tracker.config.mirror);
  const [smoothing, setSmoothing] = useState(tracker.config.smoothing);
  const [opticalMapsEnabled, setOpticalMapsEnabled] = useState(tracker.config.opticalMapsEnabled);
  const [opticalMapsFusion, setOpticalMapsFusion] = useState(tracker.config.opticalMapsFusion);
  const [cameraOverlayMap, setCameraOverlayMap] = useState<CameraOverlayMapOption>('off');
  const [isCalibrated, setIsCalibrated] = useState(false);
  const [activePresetName, setActivePresetName] = useState<string>(() => {
    const loaded = loadPresets();
    const activeId = getActivePresetId();
    return loaded.find((p) => p.id === activeId)?.name || 'Local Dev';
  });

  // 5-Second Posture Lock State
  const [isPoseLocked, setIsPoseLocked] = useState(false);
  const [lockRemainingMs, setLockRemainingMs] = useState(0);

  // Modals & Panels
  const [showSettings, setShowSettings] = useState(false);
  const [showGuide, setShowGuide] = useState(false);
  const [showPythonBridge, setShowPythonBridge] = useState(false);
  const [showModels, setShowModels] = useState(false);
  const [replay, setReplay] = useState<RecordedFrame | null>(null);
  const [saving, setSaving] = useState(false);
  const [showNetworkGraph, setShowNetworkGraph] = useState(true);
  // Periodic stats update
  const [, setTick] = useState(0);

  const modelEpoch = useRef(0);
  const modelPending = useRef(false);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [streamBusy, setStreamBusy] = useState(false);
  const initModel = useCallback(async () => {
    if (tracker.isReady()) return true;
    if (modelPending.current) return false;
    modelPending.current = true;
    const epoch = modelEpoch.current;
    setIsModelLoading(true);setModelError(null);setShowModelErrorModal(false);
    try {
      const ready = await tracker.initialize(setLoadingStatus);
      if (epoch !== modelEpoch.current) { tracker.dispose();return false; }
      if (!ready) throw new Error(tracker.lastError || 'Не удалось загрузить локальную модель');
      return true;
    } catch (error) {
      if (epoch === modelEpoch.current) {setModelError(String(error));setShowModelErrorModal(true);}
      return false;
    } finally {modelPending.current=false;if (epoch === modelEpoch.current) setIsModelLoading(false);}
  }, [tracker]);
  const pauseCapture = useCallback(() => {
    setCurrentFrame(frame => ({ ...frame, hasFace: false, rawLandmarks: undefined, tongueObservation: undefined, opticalMaps: undefined }));
    modelEpoch.current++;tracker.dispose();setIsModelLoading(false);setIsStreaming(false);
    void (async () => {try {await bridge.pause();} catch(error) {setConnectionError(String(error));}})();
  }, [tracker, bridge]);
  useEffect(() => {
    const interval = setInterval(() => setTick(t => t + 1), 500);
    const hidden = () => {if (document.hidden) pauseCapture();};
    const message = (event: MessageEvent) => {if(event.origin === location.origin && event.source === window.parent && event.data?.type === 'mocap-pause') pauseCapture();};
    window.addEventListener('message', message);document.addEventListener('visibilitychange', hidden);window.addEventListener('pagehide', pauseCapture);
    return () => {clearInterval(interval);window.removeEventListener('message',message);document.removeEventListener('visibilitychange',hidden);window.removeEventListener('pagehide',pauseCapture);pauseCapture();};
  }, [pauseCapture]);

  // Handle incoming camera frame from MocapCamera
  const handleFrame = useCallback(
    (video: HTMLVideoElement, timestamp: number) => {
      const frame = tracker.processVideoFrame(video, timestamp);
      if (frame) {
        setCurrentFrame(frame);

        if (frame.isLocked !== undefined) {
          setIsPoseLocked(frame.isLocked);
          setLockRemainingMs(frame.lockRemainingMs || 0);
        }

        // Transmit to Blender Faceit if streaming is active
        if ((isStreaming || bridge.isRecording) && frame.hasFace) {
          bridge.sendFrame(frame.weights, frame.rotation, frame.openxrWeights, frame.engine);
        }
      }
    },
    [tracker, bridge, isStreaming]
  );

  // Engine: MediaPipe alone (no models needed) or with GLR v4 (729 points with the tongue)
  const handleEngineModeChange = useCallback((mode: TrackingEngineMode) => {
    setEngineMode(mode);
    tracker.setEngineMode(mode);
  }, [tracker]);

  // Toggle Streaming
  const toggleStreaming = async () => {
    if (streamBusy) return;
    setStreamBusy(true);setConnectionError(null);
    const epoch = modelEpoch.current;
    try {
      if (isStreaming) {await bridge.stopStreaming();setIsStreaming(false);}
      else {await bridge.startStreaming();if(epoch!==modelEpoch.current){await bridge.pause();return;}setIsStreaming(true);}
    } catch(error) {setConnectionError(String(error));setIsStreaming(false);}
    finally {setStreamBusy(false);}
  };

  // Head Calibration
  const handleCalibrate = useCallback(() => {
    tracker.calibrateNeutralPose();
    setIsCalibrated(true);
    if ('vibrate' in navigator) {
      navigator.vibrate?.([20, 20]);
    }
  }, [tracker]);

  const handleResetCalibration = useCallback(() => {
    tracker.resetCalibration();
    setIsCalibrated(false);
  }, [tracker]);

  // Lock Pose for 5 seconds (Quick Posture Adjustment)
  const handleLockPose = useCallback((durationSeconds: number = 5) => {
    tracker.lockPose(durationSeconds * 1000);
    setIsPoseLocked(true);
    setLockRemainingMs(durationSeconds * 1000);
    if ('vibrate' in navigator) {
      navigator.vibrate?.([60, 40, 80]);
    }
  }, [tracker]);

  const handleUnlockPose = useCallback(() => {
    tracker.unlockPose();
    setIsPoseLocked(false);
    setLockRemainingMs(0);
    if ('vibrate' in navigator) {
      navigator.vibrate?.([30]);
    }
  }, [tracker]);

  // Keyboard Shortcuts: 'C' to calibrate, 'L' to lock/unlock pose for 5s
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) {
        return;
      }
      if (e.key === 'c' || e.key === 'C') {
        e.preventDefault();
        handleCalibrate();
      } else if (e.key === 'l' || e.key === 'L') {
        e.preventDefault();
        if (tracker.isPoseLocked()) {
          handleUnlockPose();
        } else {
          handleLockPose(5);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleCalibrate, handleLockPose, handleUnlockPose, tracker]);

  // Smoothing change
  const handleSmoothingChange = (val: number) => {
    setSmoothing(val);
    tracker.config.smoothing = val;
  };

  // Mirror toggle
  const handleToggleMirror = () => {
    const next = !mirror;
    setMirror(next);
    // Preview mirror only; anatomical channel identity stays unchanged.
  };

  // Save settings
  const handleSaveSettings = (newSettings: Partial<BridgeSettings>) => {
    bridge.saveSettings(newSettings);
    if (newSettings.rateLimitFps) {
      tracker.config.targetFps = newSettings.rateLimitFps as 30 | 60;
    }
  };

  const toggleRecording = async () => {
    if (saving) return;
    if (!bridge.isRecording && bridge.recordedFrames.length &&
        !window.confirm('Начать новый дубль? Запись в памяти будет заменена. Сохранённые дорожки останутся в проекте.')) return;
    setReplay(null);
    const epoch = modelEpoch.current;
    try {
      if (bridge.isRecording) await bridge.stopRecording();
      else await bridge.startRecording();
      if (epoch !== modelEpoch.current) await bridge.pause();
      setTick(t => t + 1);
    } catch (error) { setConnectionError(String(error)); }
  };

  // Playback is local to the preview. Neither tracking nor outgoing OSC reads this pose.
  const pose = replay || currentFrame;
  const xr = pose.openxrWeights || arkit52ToOpenXr68(pose.weights);
  const tongue = replay ? { out: xr[OPENXR_IDX.TONGUE_OUT], left: xr[OPENXR_IDX.TONGUE_LEFT], right: xr[OPENXR_IDX.TONGUE_RIGHT], up: xr[OPENXR_IDX.TONGUE_UP], down: xr[OPENXR_IDX.TONGUE_DOWN],
    confidence: replay.tongueConfidence ?? 0, source: 'none' as const } : currentFrame.tongueMetrics;
  const { stats } = bridge;
  const streaming = isStreaming && stats.status === 'connected';
  // A dropped request carries a penalty for the stability score, not a measured RTT.
  const measured = streaming && bridge.samples.slice().reverse().find(sample => sample.status !== 'dropped');
  return (
    <main className="capture">
      <header className="k-panel capture-bar">
        <div className="capture-identity">
          <h1>Faceit Mocap Bridge</h1>
          <button className="k-btn is-small" onClick={() => setShowSettings(true)}
            aria-label="Настройки Face Cap OSC"
            title={activePresetName + ' · ' + bridge.settings.targetHost + ':' + bridge.settings.targetPort}>
            Face Cap OSC <Settings size={15} />
          </button>
        </div>
        <div className="capture-connection" role="group" aria-label="Поток OSC">
          <span className="capture-state" data-on={streaming} data-error={stats.status === 'error'}>
            {streaming ? 'Поток активен' : streamBusy ? 'Соединение…' : stats.status === 'error' ? 'Ошибка OSC' : 'Поток выключен'}
            {measured && ' · ' + stats.fps + ' FPS'}
          </span>
          <span className="capture-address" title={activePresetName}>{bridge.settings.targetHost}:{bridge.settings.targetPort}</span>
          <button className="k-btn" disabled={streamBusy} onClick={toggleStreaming} aria-pressed={isStreaming}
            title="Передача движений в Faceit по OSC">
            {isStreaming ? <Square size={14}/> : <Radio size={16}/>}
            {isStreaming ? 'Остановить поток' : 'Включить поток'}
          </button>
          <button className="k-btn is-small capture-stats" aria-pressed={showNetworkGraph}
            aria-label="График OSC" title="График задержки и стабильности OSC" onClick={() => setShowNetworkGraph(v => !v)}>
            <LineChart size={16}/> {measured ? 'Задержка ' + measured.latencyMs.toFixed(1) + ' мс' : 'График'}
          </button>
        </div>
        <div className="capture-actions">
          <button className="k-btn rec-btn" disabled={saving} aria-pressed={bridge.isRecording} onClick={toggleRecording}>
            {bridge.isRecording ? <Square size={13} fill="currentColor"/> : <Circle size={13} fill="currentColor"/>}
            {bridge.isRecording ? 'Остановить запись' : 'Запись mocap'}
          </button>
          <button className="k-btn" onClick={handleCalibrate} title="Центрировать • C"><Crosshair size={16}/>Центрировать</button>
          <button className="k-btn is-sign" aria-expanded={showModels} onClick={() => setShowModels(v => !v)}
            aria-label="Выбор модели распознавания" title="Выбор модели распознавания"><Cpu size={17}/></button>
          <button className="k-btn is-sign" onClick={() => setShowPythonBridge(true)} aria-label="Как кадры идут в Faceit" title="Как кадры идут в Faceit"><Terminal size={16}/></button>
          <button className="k-btn is-sign" onClick={() => setShowGuide(true)} aria-label="Инструкция для Blender Faceit" title="Инструкция для Blender Faceit"><BookOpen size={16}/></button>
        </div>
      </header>
      {connectionError && <p role="alert" className="text-rose-300">{connectionError}</p>}
      {modelError && !isModelLoading && <button className="k-btn" onClick={() => initModel()}>
        <RefreshCw size={16}/> Повторить загрузку модели</button>}
      {/* MediaPipe Loading Overlay */}
      {isModelLoading && (
        <div className="fixed inset-0 z-50 bg-slate-950/85 backdrop-blur-md flex flex-col items-center justify-center p-6 text-center">
          <div className="w-16 h-16 rounded-2xl bg-cyan-500/20 border border-cyan-500/40 flex items-center justify-center mb-4">
            <Cpu className="w-8 h-8 text-cyan-400 animate-pulse" />
          </div>
          <h2 className="text-base font-semibold text-white mb-2">
            Загрузка нейросети для захвата мимики
          </h2>
          <p className="text-xs text-cyan-300 font-mono max-w-sm mb-4">{loadingStatus}</p>
          <div className="w-56 h-1.5 bg-slate-800 rounded-full overflow-hidden mb-6">
            <div className="h-full bg-gradient-to-r from-cyan-500 via-blue-500 to-indigo-500 rounded-full animate-pulse w-full" />
          </div>
          <button
            onClick={() => setIsModelLoading(false)}
            className="text-xs text-slate-500 hover:text-slate-300 underline transition"
          >
            Пропустить и открыть интерфейс
          </button>
        </div>
      )}

      {/* MediaPipe Error Modal */}
      {showModelErrorModal && !isModelLoading && (
        <div className="fixed inset-0 z-50 bg-slate-950/85 backdrop-blur-md flex items-center justify-center p-4">
          <div className="max-w-md w-full bg-slate-900 border border-rose-500/40 rounded-2xl p-5 shadow-2xl relative">
            <button
              onClick={() => setShowModelErrorModal(false)}
              className="absolute top-4 right-4 text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800"
              title="Закрыть"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center gap-3 mb-3">
              <div className="w-10 h-10 rounded-xl bg-rose-500/20 border border-rose-500/40 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5 text-rose-400" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-white">Ошибка загрузки нейросети</h3>
                <p className="text-xs text-rose-300">MediaPipe Face Landmarker</p>
              </div>
            </div>

            <div className="p-3 bg-slate-950/70 border border-slate-800 rounded-xl text-xs font-mono text-rose-300/90 mb-4 break-words">
              {modelError || 'Не удалось загрузить модули нейросети'}
            </div>

            <div className="space-y-2 mb-5 text-xs text-slate-400">
              <p className="font-semibold text-slate-200">Возможные причины и решения:</p>
              <ul className="list-disc pl-4 space-y-1">
                <li>
                  <strong className="text-slate-300">Аппаратное ускорение (WebGL/GPU)</strong>: убедитесь, что в браузере включено «Использовать аппаратное ускорение» в настройках системы.
                </li>
                <li>
                  <strong className="text-slate-300">Локальный fallback</strong>: система автоматически пробует процессорный режим (CPU) и встроенные модули WebAssembly.
                </li>
                <li>
                  <strong className="text-slate-300">Блокировщики</strong>: расширения вроде adblock могут блокировать скачивание файлов .task / .wasm.
                </li>
              </ul>
            </div>

            <div className="flex flex-col sm:flex-row items-center gap-2">
              <button
                onClick={() => initModel()}
                className="w-full sm:flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-500 hover:to-blue-500 text-white font-semibold text-xs transition active:scale-95 shadow-lg shadow-cyan-900/30"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Повторить попытку</span>
              </button>
              <button
                onClick={() => setShowModelErrorModal(false)}
                className="w-full sm:w-auto px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white font-medium text-xs transition"
              >
                Войти в приложение
              </button>
            </div>
          </div>
        </div>
      )}

        {/* Error message banner if any */}
        {bridge.stats.errorMessage && (
          <div className="mb-4 p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-300 text-xs flex items-center justify-between">
            <span>{bridge.stats.errorMessage}</span>
            <button
              onClick={() => setShowSettings(true)}
              className="text-xs font-semibold underline text-rose-200 ml-2"
            >
              Настройки
            </button>
          </div>
        )}

      <div hidden={!showModels}>
        <GnmModelBar
          tracker={tracker}
          engineMode={engineMode}
          activeEngine={currentFrame.engine}
          glrInferenceMs={currentFrame.glrInferenceMs}
          onEngineModeChange={handleEngineModeChange}
        />

      </div>
      <div className="capture-grid">
        <div className="capture-left">
          <section className="k-panel capture-camera">
            <div className="k-panel-head">
              <h2>Камера · Живой захват лица</h2>
              <button className="k-btn is-small" aria-expanded={showModels} onClick={() => setShowModels(v => !v)}>
                {engineMode === 'glr-v4' ? 'GLR v4' : 'MediaPipe'}
              </button>
            </div>
            <MocapCamera
              onRequestStart={initModel}
              onStopped={pauseCapture}
              onFrame={handleFrame}
              landmarks={currentFrame.rawLandmarks}
              glrLandmarks729={currentFrame.glrLandmarks729}
              glrConfidences729={currentFrame.glrConfidences729}
              engine={currentFrame.engine}
              glrInferenceMs={currentFrame.glrInferenceMs}
              tongueMetrics={currentFrame.tongueMetrics}
              hasFace={currentFrame.hasFace}
              isStreaming={isStreaming}
              mirror={mirror}
              onToggleMirror={handleToggleMirror}
              onCalibrate={handleCalibrate}
              rotation={currentFrame.rotation}
              onLockPose={handleLockPose}
              onUnlockPose={handleUnlockPose}
              isLocked={isPoseLocked}
              lockRemainingMs={lockRemainingMs}
              isTongueOut={currentFrame.isTongueOut}
              tongueScore={currentFrame.tongueScore}
              tongueObservation={currentFrame.tongueObservation}
              opticalMaps={opticalMapsEnabled ? currentFrame.opticalMaps : undefined}
              opticalOverlayMap={cameraOverlayMap}
              onClearOpticalOverlay={() => setCameraOverlayMap('off')}
            />

          </section>
          <AvatarHeadViewport
            openxrWeights={xr}
            rotation={pose.rotation}
            tongueMetrics={tongue}
            engine={pose.engine ?? 'mediapipe'}
            hasFace={!!replay || currentFrame.hasFace}
            replaying={!!replay}
          />

          <HeadPoseVisualizer
            rotation={pose.rotation}
            onCalibrate={handleCalibrate}
            onReset={handleResetCalibration}
            isCalibrated={isCalibrated}
            onLockPose={handleLockPose}
            onUnlockPose={handleUnlockPose}
            isLocked={isPoseLocked}
            lockRemainingMs={lockRemainingMs}
          />
          </div>

        <div className="capture-center">
          {showNetworkGraph && <NetworkJitterGraph bridge={bridge} isStreaming={isStreaming}
            onClose={() => setShowNetworkGraph(false)} />}
          <RecordingDrawer
            recordedFrames={bridge.recordedFrames}
            isRecording={bridge.isRecording}
            onToggleRecord={toggleRecording}
            busy={saving}
            onPreview={setReplay}
            onClear={() => {
              bridge.recordedFrames = [];
              setReplay(null);
              setTick(t => t + 1);
            }}
          />
          <OpticalMapsPanel
            opticalMaps={opticalMapsEnabled ? currentFrame.opticalMaps : undefined}
            hasFace={currentFrame.hasFace}
            mirror={mirror}
            mapsEnabled={opticalMapsEnabled}
            fusionEnabled={opticalMapsFusion}
            onToggleMapsEnabled={enabled => {
              tracker.setOpticalMapsEnabled(enabled);
              setOpticalMapsEnabled(enabled);
              if (!enabled) {
                setCameraOverlayMap('off');
                setCurrentFrame(frame => ({ ...frame, opticalMaps: undefined }));
              }
            }}
            onToggleFusionEnabled={enabled => {
              tracker.setOpticalMapsFusion(enabled);
              setOpticalMapsFusion(enabled);
            }}
            onCalibrateBaseline={() => tracker.opticalMaps.calibrateNeutralBaseline()}
            onResetBaseline={() => tracker.opticalMaps.resetBaseline()}
            cameraOverlayMap={cameraOverlayMap}
            onCameraOverlayMapChange={setCameraOverlayMap}
          />
        </div>
        <div className="capture-right">
          <BlendshapesPanel weights={pose.weights} openxrWeights={xr} tongueMetrics={tongue} tracker={tracker} />
        </div>
        <TakeFooter recordedFrames={bridge.recordedFrames} isRecording={bridge.isRecording}
          busy={saving} setBusy={setSaving} hasFace={currentFrame.hasFace} replaying={!!replay} />
      </div>
      {/* Modals & Drawers */}
      <NetworkSettingsModal
        isOpen={showSettings}
        onClose={() => setShowSettings(false)}
        settings={bridge.settings}
        onSave={handleSaveSettings}
        smoothing={smoothing}
        onSmoothingChange={handleSmoothingChange}
        bridge={bridge}
        onActivePresetChange={setActivePresetName}
        tracker={tracker}
      />

      <BlenderGuideModal
        isOpen={showGuide}
        onClose={() => setShowGuide(false)}
      />

      <PythonBridgeDrawer
        isOpen={showPythonBridge}
        onClose={() => setShowPythonBridge(false)}
      />

    </main>
  );
}
