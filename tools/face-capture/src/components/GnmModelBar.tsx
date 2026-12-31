import React, { useEffect, useRef, useState } from 'react';
import {
  Cpu,
  Download,
  FolderOpen,
  Trash2,
  PowerOff,
  CheckCircle2,
  AlertCircle,
  Loader2,
  ChevronDown,
  ChevronUp,
  Zap,
  Sparkles,
  Play,
} from 'lucide-react';
import type { FaceTracker, TrackingEngineMode } from '../services/faceTracker';
import type { GnmModelKey, GnmModelState } from '../services/glrEngine';

interface GnmModelBarProps {
  tracker: FaceTracker;
  engineMode: TrackingEngineMode;
  activeEngine: TrackingEngineMode;
  glrInferenceMs?: number;
  onEngineModeChange: (mode: TrackingEngineMode) => void;
}

const formatMb = (bytes: number): string => {
  if (!bytes || bytes <= 0) return '0 МБ';
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
};

const phaseBadge = (state: GnmModelState) => {
  switch (state.phase) {
    case 'ready':
      return {
        text: `Готова (${state.accelerator.toUpperCase()})`,
        cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
      };
    case 'downloading':
      return {
        text: `Загрузка ${formatMb(state.loadedBytes)} / ${formatMb(state.totalBytes)}`,
        cls: 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40',
      };
    case 'compiling':
      return {
        text: 'Компиляция LiteRT...',
        cls: 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40',
      };
    case 'cached':
      return {
        text: `В кэше (${formatMb(state.sizeBytes)})`,
        cls: 'bg-slate-800 text-slate-300 border-slate-700',
      };
    case 'error':
      return {
        text: 'Ошибка — откат на MediaPipe',
        cls: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
      };
    default:
      return {
        text: `Не загружена (~${formatMb(state.totalBytes)})`,
        cls: 'bg-slate-800/80 text-slate-400 border-slate-700/70',
      };
  }
};

export const GnmModelBar: React.FC<GnmModelBarProps> = ({
  tracker,
  engineMode,
  activeEngine,
  glrInferenceMs,
  onEngineModeChange,
}) => {
  const glrEngine = tracker.glrEngine;
  const [, setVersion] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [mapperTestMsg, setMapperTestMsg] = useState<string | null>(null);
  const [testingMapper, setTestingMapper] = useState(false);
  const glrFileRef = useRef<HTMLInputElement | null>(null);
  const mapperFileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const unsub = glrEngine.subscribe(() => setVersion((v) => v + 1));
    glrEngine.refreshAvailability();
    return unsub;
  }, [glrEngine]);

  const glrState = glrEngine.states.glr_small;
  const mapperState = glrEngine.states.expression_mapper;

  const handleSelectEngine = async (mode: TrackingEngineMode) => {
    onEngineModeChange(mode);
    if (mode === 'glr-v4') {
      setExpanded(true);
      if (!glrEngine.isGlrReady()) {
        const ok = await glrEngine.loadModel('glr_small');
        if (!ok) {
          // Graceful fallback: keep user informed and fall back to MediaPipe seamlessly
          onEngineModeChange('mediapipe');
        }
      }
    }
  };

  const handleLoadModel = async (key: GnmModelKey) => {
    const ok = await glrEngine.loadModel(key);
    if (ok && key === 'glr_small') {
      onEngineModeChange('glr-v4');
    }
  };

  const handleFileChange = async (
    key: GnmModelKey,
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const ok = await glrEngine.loadFromLocalFile(key, file);
    if (ok && key === 'glr_small') {
      onEngineModeChange('glr-v4');
    }
  };

  const handleUnload = () => {
    glrEngine.unloadModels();
    onEngineModeChange('mediapipe');
    setMapperTestMsg(null);
  };

  const handleClearCache = async () => {
    await glrEngine.clearCache();
    onEngineModeChange('mediapipe');
    setMapperTestMsg(null);
  };

  const handleTestMapper = async () => {
    if (!glrEngine.isMapperReady()) return;
    setTestingMapper(true);
    setMapperTestMsg(null);
    try {
      const expr383 = new Float32Array(383);
      // Arbitrary non-zero coefficients: this only checks that the model loads and runs (real ones need GNM fitting)
      expr383[0] = 1.25;
      expr383[1] = -0.65;
      expr383[4] = 0.9;
      expr383[12] = 0.75;
      const t0 = performance.now();
      const out68 = await glrEngine.runExpressionMapper(expr383);
      const dt = performance.now() - t0;
      if (out68 && out68.length === 68) {
        let active = 0;
        let maxVal = 0;
        for (let i = 0; i < 68; i++) {
          if (out68[i] > 0.05) active++;
          if (out68[i] > maxVal) maxVal = out68[i];
        }
        setMapperTestMsg(
          `LiteRT OK: 383 → 68 OpenXR за ${dt.toFixed(2)} мс (активных каналов: ${active}, макс: ${maxVal.toFixed(2)})`
        );
      } else {
        setMapperTestMsg('Модель не вернула 68 каналов OpenXR');
      }
    } catch (err) {
      setMapperTestMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingMapper(false);
    }
  };

  const isBusy =
    glrState.phase === 'downloading' ||
    glrState.phase === 'compiling' ||
    mapperState.phase === 'downloading' ||
    mapperState.phase === 'compiling';

  return (
    <div className="mb-4 rounded-2xl bg-slate-900/85 border border-slate-800 shadow-xl overflow-hidden">
      {/* Compact Header Row */}
      <div className="px-3.5 py-2.5 flex flex-col md:flex-row items-stretch md:items-center justify-between gap-2.5">
        {/* Segmented Dual-Mode Switcher */}
        <div className="flex items-center gap-2 flex-wrap">
          <div className="k-seg">
            <button
              type="button"
              onClick={() => handleSelectEngine('mediapipe')} aria-pressed={engineMode === 'mediapipe'}
            >
              <Zap className="w-3.5 h-3.5" />
              <span>MediaPipe</span>
            </button>

            <button
              type="button"
              onClick={() => handleSelectEngine('glr-v4')} aria-pressed={engineMode === 'glr-v4'}
            >
              {isBusy ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Sparkles className="w-3.5 h-3.5" />
              )}
              <span>Google GLR v4 (729 точек)</span>
            </button>
          </div>

          {/* Live Active Engine Telemetry */}
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400 font-mono">
            <span
              className={`w-2 h-2 rounded-full ${
                activeEngine === 'glr-v4' ? 'bg-emerald-400 animate-pulse' : 'bg-cyan-400'
              }`}
            />
            <span className="text-slate-300">
              {activeEngine === 'glr-v4'
                ? `GLR v4 + 66 pts языка (${glrState.accelerator.toUpperCase()}${
                    glrInferenceMs ? ` • ${glrInferenceMs.toFixed(0)}мс` : ''
                  })`
                : 'MediaPipe · 478 точек'}
            </span>
          </div>
        </div>

        {/* Right Controls: Quick Download & Expand Model Manager */}
        <div className="flex flex-wrap items-center justify-between md:justify-end gap-2">
          {glrState.phase !== 'ready' && (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => {
                setExpanded(true);
                handleLoadModel('glr_small');
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-300 text-xs font-semibold transition disabled:opacity-50"
            >
              {glrState.phase === 'downloading' || glrState.phase === 'compiling' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Download className="w-3.5 h-3.5" />
              )}
              <span>
                {glrState.phase === 'cached'
                  ? 'Запустить GLR v4'
                  : 'Загрузить GLR v4 (33 МБ)'}
              </span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-slate-800/80 hover:bg-slate-700/80 border border-slate-700/70 text-slate-300 text-xs font-medium transition"
          >
            <Cpu className="w-3.5 h-3.5 text-cyan-400" />
            <span>Модели GNM v4</span>
            {expanded ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Download Progress Bar (visible even when collapsed if downloading) */}
      {(glrState.phase === 'downloading' || mapperState.phase === 'downloading') && (
        <div className="px-3.5 pb-2.5">
          {[glrState, mapperState]
            .filter((m) => m.phase === 'downloading')
            .map((m) => {
              const pct =
                m.totalBytes > 0
                  ? Math.min(100, Math.round((m.loadedBytes / m.totalBytes) * 100))
                  : 0;
              return (
                <div key={m.key} className="space-y-1">
                  <div className="flex items-center justify-between text-[11px] font-mono text-cyan-300">
                    <span>
                      Загрузка {m.label} ({m.repo})...
                    </span>
                    <span>
                      {formatMb(m.loadedBytes)} / {formatMb(m.totalBytes)} ({pct}%)
                    </span>
                  </div>
                  <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-cyan-500 to-emerald-400 transition-all duration-150"
                      style={{ width: `${Math.max(4, pct)}%` }}
                    />
                  </div>
                </div>
              );
            })}
        </div>
      )}

      {/* Expanded GNM v4 / GLR v4 Model Manager Drawer */}
      {expanded && (
        <div className="border-t border-slate-800 bg-slate-950/60 px-3.5 py-3 space-y-3">
          {/* Hidden file inputs for offline manual .tflite upload */}
          <input
            ref={glrFileRef}
            type="file"
            accept=".tflite"
            className="hidden"
            onChange={(e) => handleFileChange('glr_small', e)}
          />
          <input
            ref={mapperFileRef}
            type="file"
            accept=".tflite"
            className="hidden"
            onChange={(e) => handleFileChange('expression_mapper', e)}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {([glrState, mapperState] as GnmModelState[]).map((m) => {
              const badge = phaseBadge(m);
              const pct =
                m.totalBytes > 0
                  ? Math.min(100, Math.round((m.loadedBytes / m.totalBytes) * 100))
                  : 0;
              const isModelBusy =
                m.phase === 'downloading' || m.phase === 'compiling';

              return (
                <div
                  key={m.key}
                  className="p-3 rounded-xl bg-slate-900/90 border border-slate-800 flex flex-col justify-between gap-2.5"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2 mb-1">
                      <div>
                        <h4 className="text-xs font-semibold text-white">{m.label}</h4>
                        <span className="text-[10px] font-mono text-slate-400">
                          huggingface.co/{m.repo} • Apache-2.0
                        </span>
                      </div>
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded-md border font-mono shrink-0 ${badge.cls}`}
                      >
                        {badge.text}
                      </span>
                    </div>

                    {m.phase === 'downloading' && (
                      <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden my-2">
                        <div
                          className="h-full bg-cyan-400 transition-all"
                          style={{ width: `${Math.max(5, pct)}%` }}
                        />
                      </div>
                    )}

                    {m.phase === 'ready' && m.inputShape && (
                      <div className="text-[10px] font-mono text-slate-400 mt-1 flex items-center gap-1.5">
                        <CheckCircle2 className="w-3 h-3 text-emerald-400 shrink-0" />
                        <span>
                          Вход: [{m.inputShape.join('×')}] {m.inputDtype} • Источник:{' '}
                          {m.source}
                        </span>
                      </div>
                    )}

                    {m.error && (
                      <div className="mt-1.5 p-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-[10px] text-rose-300 flex items-start gap-1.5">
                        <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                        <span className="break-words">{m.error}</span>
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/80">
                    {m.phase !== 'ready' ? (
                      <button
                        type="button"
                        disabled={isModelBusy}
                        onClick={() => handleLoadModel(m.key)}
                        className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-semibold transition disabled:opacity-50"
                      >
                        {isModelBusy ? (
                          <Loader2 className="w-3 h-3 animate-spin" />
                        ) : (
                          <Download className="w-3 h-3" />
                        )}
                        <span>
                          {m.phase === 'cached'
                            ? 'Скомпилировать из кэша'
                            : 'Автозагрузка с HF'}
                        </span>
                      </button>
                    ) : (
                      m.key === 'expression_mapper' && (
                        <button
                          type="button"
                          disabled={testingMapper}
                          onClick={handleTestMapper}
                          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-emerald-600/25 hover:bg-emerald-600/35 border border-emerald-500/40 text-emerald-200 text-[11px] font-semibold transition disabled:opacity-50"
                        >
                          <Play className="w-3 h-3" />
                          <span>
                            {testingMapper ? 'Выполнение...' : 'Тест 383 → 68 OpenXR'}
                          </span>
                        </button>
                      )
                    )}

                    <button
                      type="button"
                      disabled={isModelBusy}
                      onClick={() =>
                        m.key === 'glr_small'
                          ? glrFileRef.current?.click()
                          : mapperFileRef.current?.click()
                      }
                      className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[11px] font-medium border border-slate-700 transition disabled:opacity-50"
                      title="Загрузить локальный .tflite файл с диска (оффлайн-режим)"
                    >
                      <FolderOpen className="w-3 h-3 text-amber-400" />
                      <span>Локальный .tflite</span>
                    </button>
                  </div>

                  {m.key === 'expression_mapper' && mapperTestMsg && (
                    <div className="text-[10px] font-mono text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-2 py-1">
                      {mapperTestMsg}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Footer info & cache cleanup */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400 pt-1">
            <span>
              Приложение работает <strong className="text-slate-200">без моделей</strong> (MediaPipe + Optical CV) и с автозагрузкой <strong className="text-emerald-300">Google GLR v4</strong> через LiteRT.js на процессоре (WASM).
            </span>

            <div className="flex items-center gap-1.5">
              {(glrState.phase === 'ready' || mapperState.phase === 'ready') && (
                <button
                  type="button"
                  onClick={handleUnload}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-300 text-[11px] border border-slate-700 transition"
                >
                  <PowerOff className="w-3 h-3" />
                  <span>Выгрузить (на MediaPipe)</span>
                </button>
              )}

              {(glrState.phase !== 'not_downloaded' ||
                mapperState.phase !== 'not_downloaded') && (
                <button
                  type="button"
                  onClick={handleClearCache}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-rose-900/40 text-rose-300 text-[11px] border border-slate-700 transition"
                >
                  <Trash2 className="w-3 h-3" />
                  <span>Очистить кэш</span>
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
