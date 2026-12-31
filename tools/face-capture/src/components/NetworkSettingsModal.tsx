import React, { useState, useEffect, useRef } from 'react';
import {
  type BridgeSettings,
  type BridgeMode,
  NetworkBridge,
} from '../services/networkBridge';
import type { FaceTracker } from '../services/faceTracker';
import {
  NetworkPreset,
  loadPresets,
  savePresets,
  getActivePresetId,
  setActivePresetId,
  isPresetMatching,
  createPreset,
  exportPresetsJson,
  importPresetsJson,
  DEFAULT_PRESETS,
} from '../services/networkPresets';
import {
  Wifi,
  Settings,
  Zap,
  Server,
  Activity,
  Sliders,
  CheckCircle2,
  AlertCircle,
  X,
  Radio,
  Bookmark,
  Plus,
  Trash2,
  RotateCcw,
  RefreshCw,
  Upload,
  Download,
  Check,
  Copy,
  Sparkles,
  Save,
  ChevronDown,
  Layers,
  FileText,
} from 'lucide-react';

interface NetworkSettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  settings: BridgeSettings;
  onSave: (newSettings: Partial<BridgeSettings>) => void;
  smoothing: number;
  onSmoothingChange: (val: number) => void;
  bridge: NetworkBridge;
  onActivePresetChange?: (presetName: string) => void;
  tracker?: FaceTracker;
}

export const NetworkSettingsModal: React.FC<NetworkSettingsModalProps> = ({
  isOpen,
  onClose,
  settings,
  onSave,
  smoothing,
  onSmoothingChange,
  bridge,
  onActivePresetChange,
  tracker,
}) => {
  // Current Form state
  const [form, setForm] = useState<BridgeSettings>(settings);
  const [currentSmoothing, setCurrentSmoothing] = useState<number>(smoothing);
  const [tongueDetection, setTongueDetection] = useState<boolean>(() => tracker?.config.tongueDetection ?? true);
  const [tongueSensitivity, setTongueSensitivity] = useState<number>(() => tracker?.config.tongueSensitivity ?? 1.0);
  const [adaptiveFiltering, setAdaptiveFiltering] = useState<boolean>(() => tracker?.config.adaptiveFiltering ?? true);
  const [localIps, setLocalIps] = useState<{ iface: string; ip: string }[]>([]);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [isTesting, setIsTesting] = useState(false);

  // Presets State
  const [presets, setPresets] = useState<NetworkPreset[]>(() => loadPresets());
  const [activePresetId, setActiveId] = useState<string>(() => getActivePresetId());
  const [feedbackNotice, setFeedbackNotice] = useState<{ text: string; type: 'success' | 'info' | 'error' } | null>(null);

  // Modals & Panels inside settings
  const [showNewPresetForm, setShowNewPresetForm] = useState(false);
  const [showManagePresets, setShowManagePresets] = useState(false);
  const [newPresetName, setNewPresetName] = useState('');
  const [newPresetDesc, setNewPresetDesc] = useState('');
  const [importJsonText, setImportJsonText] = useState('');
  const [importStatus, setImportStatus] = useState<string | null>(null);
  const [showImportArea, setShowImportArea] = useState(false);

  // File import ref
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setForm(settings);
    setCurrentSmoothing(smoothing);
  }, [settings, smoothing, isOpen]);

  // Load presets on open
  useEffect(() => {
    if (isOpen) {
      const loaded = loadPresets();
      setPresets(loaded);
      const activeId = getActivePresetId();
      setActiveId(activeId);
      const active = loaded.find((p) => p.id === activeId);
      if (active && onActivePresetChange) {
        onActivePresetChange(active.name);
      }
    }
  }, [isOpen, onActivePresetChange]);

  // The target is fixed (127.0.0.1:9001), there are no addresses to offer.
  useEffect(() => {
    if (isOpen) {
      setLocalIps([]);
    }
  }, [isOpen]);

  // Active preset reference
  const activePreset = presets.find((p) => p.id === activePresetId) || presets[0];

  // Check if current form is modified from active preset
  const isModified = activePreset
    ? !isPresetMatching(activePreset, form, currentSmoothing)
    : false;

  const showNotice = (text: string, type: 'success' | 'info' | 'error' = 'success') => {
    setFeedbackNotice({ text, type });
    setTimeout(() => {
      setFeedbackNotice(null);
    }, 3200);
  };

  // Switch to a preset
  const handleSelectPreset = (preset: NetworkPreset) => {
    setActiveId(preset.id);
    setActivePresetId(preset.id);

    // Apply preset settings to form and smoothing
    setForm({ ...preset.settings });
    setCurrentSmoothing(preset.smoothing);
    onSmoothingChange(preset.smoothing);

    if (onActivePresetChange) {
      onActivePresetChange(preset.name);
    }

    showNotice(`Профиль «${preset.name}» загружен (${preset.settings.targetHost}:${preset.settings.targetPort})`);
  };

  // Reset form to current active preset
  const handleResetToActivePreset = () => {
    if (!activePreset) return;
    setForm({ ...activePreset.settings });
    setCurrentSmoothing(activePreset.smoothing);
    onSmoothingChange(activePreset.smoothing);
    showNotice(`Значения сброшены к профилю «${activePreset.name}»`, 'info');
  };

  // Update current preset with current form values
  const handleUpdateCurrentPreset = () => {
    if (!activePreset) return;
    const updatedPresets = presets.map((p) => {
      if (p.id === activePreset.id) {
        return {
          ...p,
          settings: { ...form },
          smoothing: currentSmoothing,
          updatedAt: Date.now(),
        };
      }
      return p;
    });

    setPresets(updatedPresets);
    savePresets(updatedPresets);
    showNotice(`Профиль «${activePreset.name}» успешно обновлен`);
  };

  // Create new preset
  const handleCreateNewPreset = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!newPresetName.trim()) {
      showNotice('Введите название профиля', 'error');
      return;
    }

    const created = createPreset(newPresetName, newPresetDesc, form, currentSmoothing);
    const updatedPresets = [...presets, created];
    setPresets(updatedPresets);
    savePresets(updatedPresets);

    setActiveId(created.id);
    setActivePresetId(created.id);
    if (onActivePresetChange) {
      onActivePresetChange(created.name);
    }

    setNewPresetName('');
    setNewPresetDesc('');
    setShowNewPresetForm(false);
    showNotice(`Создан новый профиль: «${created.name}»`);
  };

  // Delete preset
  const handleDeletePreset = (id: string, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    const presetToDelete = presets.find((p) => p.id === id);
    if (!presetToDelete) return;

    if (presetToDelete.isBuiltIn && presets.length <= 1) {
      showNotice('Нельзя удалить единственный оставшийся профиль', 'error');
      return;
    }

    const updatedPresets = presets.filter((p) => p.id !== id);
    setPresets(updatedPresets);
    savePresets(updatedPresets);

    if (activePresetId === id) {
      const fallback = updatedPresets[0] || DEFAULT_PRESETS[0];
      handleSelectPreset(fallback);
    }

    showNotice(`Профиль «${presetToDelete.name}» удален`, 'info');
  };

  // Reset all presets to default
  const handleResetAllDefaults = () => {
    if (window.confirm('Сбросить все профили к стандартным (Local Dev, Studio WiFi, Remote PC)?')) {
      setPresets(DEFAULT_PRESETS);
      savePresets(DEFAULT_PRESETS);
      handleSelectPreset(DEFAULT_PRESETS[0]);
      showNotice('Восстановлены стандартные профили', 'info');
    }
  };

  // Export Presets as JSON
  const handleExportJson = () => {
    const jsonStr = exportPresetsJson(presets);
    navigator.clipboard
      ?.writeText(jsonStr)
      .then(() => {
        showNotice('JSON профилей скопирован в буфер обмена!');
      })
      .catch(() => {
        // Fallback: trigger download
        const blob = new Blob([jsonStr], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `faceit-mocap-presets-${new Date().toISOString().slice(0, 10)}.json`;
        a.click();
        URL.revokeObjectURL(url);
        showNotice('Файл пресетов скачан');
      });
  };

  // Import Presets from JSON
  const handleApplyImport = () => {
    if (!importJsonText.trim()) {
      setImportStatus('Введите или вставьте JSON');
      return;
    }

    const res = importPresetsJson(importJsonText);
    if (res.success && res.presets) {
      setPresets(res.presets);
      savePresets(res.presets);
      if (res.presets.length > 0) {
        handleSelectPreset(res.presets[0]);
      }
      setImportStatus(null);
      setImportJsonText('');
      setShowImportArea(false);
      showNotice(res.message);
    } else {
      setImportStatus(res.message);
    }
  };

  // File Upload import
  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      const content = event.target?.result as string;
      if (content) {
        const res = importPresetsJson(content);
        if (res.success && res.presets) {
          setPresets(res.presets);
          savePresets(res.presets);
          if (res.presets.length > 0) {
            handleSelectPreset(res.presets[0]);
          }
          showNotice(res.message);
        } else {
          showNotice(res.message, 'error');
        }
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  const handleTestConnection = async () => {
    setIsTesting(true);
    setTestResult(null);
    try {
      const res = await bridge.sendTestPing();
      setTestResult(res);
    } catch (err: unknown) {
      setTestResult({
        success: false,
        message: err instanceof Error ? err.message : 'Ошибка тестирования',
      });
    } finally {
      setIsTesting(false);
    }
  };

  const handleRestoreConnection = async () => {
    setIsTesting(true);
    setTestResult(null);
    try {
      const ok = await bridge.restoreUdpConnection('Ручной перезапуск из настроек');
      if (ok) {
        setTestResult({
          success: true,
          message: `Связь с BuildBible подтверждена; приём проверьте в Faceit`,
        });
      } else {
        setTestResult({
          success: false,
          message: bridge.stats.errorMessage || 'Не удалось восстановить соединение UDP',
        });
      }
    } catch (err: unknown) {
      setTestResult({
        success: false,
        message: err instanceof Error ? err.message : 'Ошибка восстановления UDP',
      });
    } finally {
      setIsTesting(false);
    }
  };

  const handleSave = () => {
    onSave(form);
    onSmoothingChange(currentSmoothing);
    if (tracker) {
      tracker.config.tongueDetection = tongueDetection;
      tracker.config.tongueSensitivity = tongueSensitivity;
      tracker.config.adaptiveFiltering = adaptiveFiltering;
    }
    try {
      localStorage.setItem('faceit_tracker_tongue', String(tongueDetection));
      localStorage.setItem('faceit_tracker_tongue_sens', String(tongueSensitivity));
      localStorage.setItem('faceit_tracker_adaptive', String(adaptiveFiltering));
    } catch {
      // ignore
    }
    onClose();
  };

  // Get icon for preset mode
  const getPresetIcon = (mode: BridgeMode, isBuiltIn?: boolean) => {
    if (mode === 'python_bridge_http') {
      return <Zap className="w-3.5 h-3.5 text-orange-400 shrink-0" />;
    }
    if (isBuiltIn) {
      return <Wifi className="w-3.5 h-3.5 text-cyan-400 shrink-0" />;
    }
    return <Server className="w-3.5 h-3.5 text-emerald-400 shrink-0" />;
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-xs p-3 sm:p-4 overflow-y-auto">
      <div className="w-full max-w-lg rounded-2xl bg-slate-900 border border-slate-700/80 p-5 shadow-2xl text-slate-200 animate-in fade-in zoom-in-95 duration-150 my-auto max-h-[92vh] flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between pb-3 border-b border-slate-800 shrink-0">
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg bg-cyan-500/20 border border-cyan-500/40 flex items-center justify-center">
              <Wifi className="w-4 h-4 text-cyan-400" />
            </div>
            <div>
              <h3 className="font-semibold text-white text-base leading-tight">
                Настройки Faceit OSC Bridge
              </h3>
              <p className="text-[11px] text-slate-400">
                Профили подключений к Blender и параметры передачи
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
            title="Закрыть"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Feedback Notice Toast */}
        {feedbackNotice && (
          <div
            className={`mt-3 py-1.5 px-3 rounded-xl text-xs flex items-center gap-2 animate-in fade-in duration-200 ${
              feedbackNotice.type === 'error'
                ? 'bg-rose-500/20 border border-rose-500/40 text-rose-300'
                : feedbackNotice.type === 'info'
                ? 'bg-amber-500/20 border border-amber-500/40 text-amber-300'
                : 'bg-emerald-500/20 border border-emerald-500/40 text-emerald-300'
            }`}
          >
            <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
            <span className="font-medium">{feedbackNotice.text}</span>
          </div>
        )}

        {/* Modal Scrollable Body */}
        <div className="overflow-y-auto pr-1 mt-3 space-y-4 text-xs flex-1">
          {/* ======================================================== */}
          {/* CONFIGURATION PRESETS SECTION                            */}
          {/* ======================================================== */}
          <div className="p-3 bg-slate-950/80 border border-slate-800 rounded-xl space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <Bookmark className="w-3.5 h-3.5 text-cyan-400" />
                <span className="font-semibold text-slate-200 text-xs">
                  Профили подключения (Presets)
                </span>
                <span className="text-[10px] text-slate-400 bg-slate-800 px-1.5 py-0.5 rounded-full font-mono">
                  {presets.length}
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setShowNewPresetForm((v) => !v)}
                  className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium border transition ${
                    showNewPresetForm
                      ? 'bg-cyan-500 text-white border-cyan-400'
                      : 'bg-slate-800 hover:bg-slate-700 text-cyan-300 border-slate-700'
                  }`}
                  title="Создать новый профиль из текущих настроек"
                >
                  <Plus className="w-3 h-3" />
                  <span>{showNewPresetForm ? 'Отмена' : 'Новый профиль'}</span>
                </button>

                <button
                  type="button"
                  onClick={() => setShowManagePresets((v) => !v)}
                  className={`p-1 rounded-lg border transition ${
                    showManagePresets
                      ? 'bg-slate-700 text-white border-slate-600'
                      : 'bg-slate-800 hover:bg-slate-700 text-slate-300 border-slate-700'
                  }`}
                  title="Управление и экспорт/импорт профилей"
                >
                  <Settings className="w-3 h-3" />
                </button>
              </div>
            </div>

            {/* Presets Horizontal Switcher Carousel / Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
              {presets.map((preset) => {
                const isActive = preset.id === activePresetId;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => handleSelectPreset(preset)}
                    className={`relative p-2 rounded-xl text-left border transition group flex flex-col justify-between ${
                      isActive
                        ? 'bg-cyan-500/15 border-cyan-500/60 shadow-xs shadow-cyan-900/30 ring-1 ring-cyan-500/30'
                        : 'bg-slate-900/90 border-slate-800 hover:border-slate-700 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <div className="flex items-center gap-1 min-w-0">
                        {getPresetIcon(preset.settings.mode, preset.isBuiltIn)}
                        <span
                          className={`font-semibold text-xs truncate ${
                            isActive ? 'text-white' : 'text-slate-300'
                          }`}
                        >
                          {preset.name}
                        </span>
                      </div>
                      {isActive && (
                        <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 shrink-0 animate-pulse" />
                      )}
                    </div>

                    <div className="text-[10px] font-mono text-slate-400 truncate">
                      {preset.settings.targetHost}:{preset.settings.targetPort}
                    </div>

                    <div className="flex items-center justify-between mt-1 text-[9px] text-slate-400">
                      <span>{preset.settings.rateLimitFps} FPS</span>
                      <span>{Math.round(preset.smoothing * 100)}% сглаж.</span>
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Active Preset Description & Status */}
            {activePreset && (
              <div className="pt-1 text-[11px] flex items-center justify-between text-slate-400">
                <span className="truncate pr-2">
                  <strong className="text-slate-300">{activePreset.name}:</strong>{' '}
                  {activePreset.description}
                </span>
                {activePreset.isBuiltIn && (
                  <span className="shrink-0 text-[10px] text-cyan-400/80 bg-cyan-950/60 px-1.5 py-0.5 rounded border border-cyan-800/40">
                    Стандартный
                  </span>
                )}
              </div>
            )}

            {/* Modified State Banner with Quick Save & Reset Actions */}
            {isModified && activePreset && (
              <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2 animate-in fade-in duration-200">
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-amber-400 animate-ping shrink-0" />
                  <span className="text-[11px] text-amber-200">
                    Настройки изменены относительно <strong>«{activePreset.name}»</strong>
                  </span>
                </div>
                <div className="flex items-center gap-1.5 w-full sm:w-auto justify-end">
                  <button
                    type="button"
                    onClick={handleResetToActivePreset}
                    className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[10px] font-medium border border-slate-700 transition flex items-center gap-1"
                    title="Сбросить введенные значения к профилю"
                  >
                    <RotateCcw className="w-3 h-3 text-slate-400" />
                    <span>Сбросить</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleUpdateCurrentPreset}
                    className="px-2.5 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-[10px] shadow-sm transition flex items-center gap-1"
                    title="Перезаписать текущий профиль этими настройками"
                  >
                    <Save className="w-3 h-3" />
                    <span>Обновить пресет</span>
                  </button>
                </div>
              </div>
            )}

            {/* New Preset Inline Creation Form */}
            {showNewPresetForm && (
              <form
                onSubmit={handleCreateNewPreset}
                className="p-3 bg-slate-900 border border-cyan-500/40 rounded-xl space-y-2.5 animate-in fade-in duration-150"
              >
                <div className="flex items-center justify-between pb-1.5 border-b border-slate-800">
                  <span className="font-semibold text-xs text-cyan-300 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
                    Сохранить текущие параметры как новый профиль
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowNewPresetForm(false)}
                    className="text-slate-400 hover:text-white"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>

                <div className="space-y-2">
                  <div>
                    <label className="block text-[11px] text-slate-300 font-medium mb-1">
                      Имя профиля:
                    </label>
                    <input
                      type="text"
                      value={newPresetName}
                      onChange={(e) => setNewPresetName(e.target.value)}
                      placeholder="например: Studio Rig B, WiFi 5GHz, Home PC"
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-1.5 text-white text-xs focus:outline-none focus:border-cyan-500"
                      autoFocus
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] text-slate-300 font-medium mb-1">
                      Описание (необязательно):
                    </label>
                    <input
                      type="text"
                      value={newPresetDesc}
                      onChange={(e) => setNewPresetDesc(e.target.value)}
                      placeholder="например: Рабочая станция аниматора на втором этаже"
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-1.5 text-white text-xs focus:outline-none focus:border-cyan-500"
                    />
                  </div>

                  {/* Summary of what will be saved */}
                  <div className="p-2 bg-slate-950/70 border border-slate-800 rounded-lg text-[10px] text-slate-400 grid grid-cols-2 gap-1 font-mono">
                    <div>
                      Хост: <span className="text-white">{form.targetHost}:{form.targetPort}</span>
                    </div>
                    <div>
                      Режим: <span className="text-white">{form.mode}</span>
                    </div>
                    <div>
                      Частота: <span className="text-white">{form.rateLimitFps} FPS</span>
                    </div>
                    <div>
                      Сглаживание: <span className="text-white">{Math.round(currentSmoothing * 100)}%</span>
                    </div>
                  </div>
                </div>

                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setShowNewPresetForm(false)}
                    className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs transition"
                  >
                    Отмена
                  </button>
                  <button
                    type="submit"
                    className="px-3.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white font-semibold text-xs shadow-md shadow-cyan-900/40 transition"
                  >
                    Сохранить профиль
                  </button>
                </div>
              </form>
            )}

            {/* Manage & Import/Export Panel */}
            {showManagePresets && (
              <div className="p-3 bg-slate-900/95 border border-slate-700 rounded-xl space-y-3 animate-in fade-in duration-150">
                <div className="flex items-center justify-between pb-1.5 border-b border-slate-800">
                  <span className="font-semibold text-xs text-white flex items-center gap-1.5">
                    <Sliders className="w-3.5 h-3.5 text-cyan-400" />
                    Управление профилями и синхронизация
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowManagePresets(false)}
                    className="text-slate-400 hover:text-white"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>

                {/* Profiles management list */}
                <div className="space-y-1.5 max-h-36 overflow-y-auto pr-1">
                  {presets.map((p) => (
                    <div
                      key={p.id}
                      className="flex items-center justify-between p-2 rounded-lg bg-slate-950/70 border border-slate-800 text-xs"
                    >
                      <div className="min-w-0 pr-2">
                        <div className="font-medium text-slate-200 truncate flex items-center gap-1.5">
                          {p.name}
                          {p.isBuiltIn && (
                            <span className="text-[9px] text-cyan-400 bg-cyan-950/80 px-1 py-0.2 rounded border border-cyan-800/40">
                              Встроенный
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-400 font-mono truncate">
                          {p.settings.targetHost}:{p.settings.targetPort} • {p.settings.rateLimitFps} FPS
                        </div>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        {p.id !== activePresetId && (
                          <button
                            type="button"
                            onClick={() => handleSelectPreset(p)}
                            className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 text-[10px] transition"
                            title="Сделать активным"
                          >
                            Выбрать
                          </button>
                        )}
                        {!p.isBuiltIn && (
                          <button
                            type="button"
                            onClick={(e) => handleDeletePreset(p.id, e)}
                            className="p-1 rounded text-rose-400 hover:bg-rose-500/20 hover:text-rose-300 transition"
                            title="Удалить пользовательский профиль"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Import / Export & Reset actions */}
                <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800">
                  <button
                    type="button"
                    onClick={handleExportJson}
                    className="flex-1 min-w-[120px] py-1.5 px-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium border border-slate-700 flex items-center justify-center gap-1.5 transition"
                    title="Скопировать JSON профилей в буфер обмена"
                  >
                    <Download className="w-3.5 h-3.5 text-cyan-400" />
                    <span>Экспорт JSON</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setShowImportArea((v) => !v)}
                    className="flex-1 min-w-[120px] py-1.5 px-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium border border-slate-700 flex items-center justify-center gap-1.5 transition"
                    title="Импортировать профили из JSON текста или файла"
                  >
                    <Upload className="w-3.5 h-3.5 text-emerald-400" />
                    <span>Импорт JSON</span>
                  </button>

                  <button
                    type="button"
                    onClick={handleResetAllDefaults}
                    className="py-1.5 px-2 rounded-lg bg-slate-800 hover:bg-rose-900/30 text-slate-400 hover:text-rose-300 text-[11px] border border-slate-700 transition flex items-center gap-1"
                    title="Сбросить все профили к начальным заводским"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>Сброс</span>
                  </button>
                </div>

                {/* Import Area Drawer */}
                {showImportArea && (
                  <div className="p-2.5 bg-slate-950 border border-slate-800 rounded-xl space-y-2 animate-in fade-in">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-medium text-slate-300">
                        Вставьте JSON профилей или загрузите файл:
                      </span>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".json"
                        onChange={handleFileUpload}
                        className="hidden"
                      />
                      <button
                        type="button"
                        onClick={() => fileInputRef.current?.click()}
                        className="text-[10px] text-cyan-400 hover:underline"
                      >
                        Выбрать .json файл...
                      </button>
                    </div>

                    <textarea
                      value={importJsonText}
                      onChange={(e) => setImportJsonText(e.target.value)}
                      placeholder='[{"name": "Studio Rig", "settings": {...}}]'
                      rows={3}
                      className="w-full bg-slate-900 border border-slate-800 rounded-lg p-2 text-white font-mono text-[10px] focus:outline-none focus:border-cyan-500"
                    />

                    {importStatus && (
                      <div className="text-[11px] text-rose-400">{importStatus}</div>
                    )}

                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setShowImportArea(false);
                          setImportStatus(null);
                        }}
                        className="px-2.5 py-1 rounded bg-slate-800 text-slate-300 text-[11px]"
                      >
                        Отмена
                      </button>
                      <button
                        type="button"
                        onClick={handleApplyImport}
                        className="px-3 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-[11px] transition"
                      >
                        Применить импорт
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-slate-300">
            <strong>BuildBible → Faceit</strong>
            <p className="mt-2 text-xs">Каналы и поворот головы передаёт сама BuildBible: в Face Cap на этом компьютере, 127.0.0.1:9001. Отдельный мост запускать не нужно.</p>
          </div>

          {/* OSC output format (52 ARKit / 68 OpenXR / both) */}
          <div className="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-2">
            <div>
              <span className="block font-medium text-slate-200">Что передавать</span>
              <span className="text-[11px] text-slate-400">
                Faceit читает 52 ARKit (/W). 68 OpenXR (/XR/W, с 5 каналами языка) — для других приёмников.
              </span>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {([
                { id: 'arkit52', label: '52 ARKit' },
                { id: 'both', label: 'Оба (52 + 68)' },
                { id: 'openxr68', label: '68 OpenXR' },
              ] as const).map((opt) => (
                <button key={opt.id} type="button" onClick={() => setForm({ ...form, outputFormat: opt.id })}
                  className={`py-1.5 px-2 rounded-lg border text-[11px] font-semibold transition ${
                    (form.outputFormat ?? 'arkit52') === opt.id
                      ? 'bg-cyan-500/20 border-cyan-500/60 text-cyan-200'
                      : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-slate-200'}`}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Smoothing Filter */}
          <div>
            <div className="flex items-center justify-between mb-1">
              <span className="text-slate-300 font-medium">Сглаживание движений:</span>
              <span className="font-mono text-cyan-400 font-semibold">{Math.round(currentSmoothing * 100)}%</span>
            </div>
            <input
              type="range"
              min="0"
              max="0.85"
              step="0.05"
              value={currentSmoothing}
              onChange={(e) => {
                const val = parseFloat(e.target.value);
                setCurrentSmoothing(val);
                onSmoothingChange(val);
              }}
              className="w-full accent-cyan-500 bg-slate-800 h-1.5 rounded-lg appearance-none cursor-pointer"
            />
            <div className="flex justify-between text-[10px] text-slate-400 mt-1">
              <span>Быстрый отклик (0%)</span>
              <span>Кинематографичное (85%)</span>
            </div>
          </div>

          {/* Tracking Accuracy & Tongue Detection Section */}
          <div className="p-3 bg-slate-950/70 border border-slate-800 rounded-xl space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <span className="block font-medium text-slate-200 text-xs">
                  Оптическая детекция языка (tongueOut)
                </span>
                <span className="text-[11px] text-slate-400">
                  Эвристика цвета и выступания за нижнюю губу (#51). Направление языка не определяется; освещение и губы могут мешать.
                </span>
              </div>
              <label className="relative inline-flex items-center cursor-pointer shrink-0">
                <input
                  type="checkbox"
                  checked={tongueDetection}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setTongueDetection(checked);
                    if (tracker) tracker.config.tongueDetection = checked;
                    try {
                      localStorage.setItem('faceit_tracker_tongue', String(checked));
                    } catch {}
                  }}
                  className="sr-only peer"
                />
                <div className="w-9 h-5 bg-slate-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-rose-500"></div>
              </label>
            </div>

            {/* Tongue Sensitivity Slider */}
            {tongueDetection && (
              <div className="pl-2.5 border-l-2 border-rose-500/40 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-slate-300 text-[11px] font-medium">Чувствительность языка:</span>
                  <span className="font-mono text-rose-400 font-semibold text-xs">
                    {Math.round(tongueSensitivity * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min="0.7"
                  max="1.5"
                  step="0.05"
                  value={tongueSensitivity}
                  onChange={(e) => {
                    const val = parseFloat(e.target.value);
                    setTongueSensitivity(val);
                    if (tracker) tracker.config.tongueSensitivity = val;
                    try {
                      localStorage.setItem('faceit_tracker_tongue_sens', String(val));
                    } catch {}
                  }}
                  className="w-full accent-rose-500 bg-slate-800 h-1.5 rounded-lg appearance-none cursor-pointer"
                />
                <div className="flex justify-between text-[9px] text-slate-400">
                  <span>Мягкая (70%)</span>
                  <span>Стандарт (100%)</span>
                  <span>Высокая (150%)</span>
                </div>
              </div>
            )}

            <p className="text-xs text-slate-400">Общая амплитуда, области и отдельные каналы настраиваются в основной панели «52 ARKit».</p>

            {/* Adaptive 1€ Filter */}
            <div className="flex items-center justify-between gap-3 pt-2 border-t border-slate-800/80">
              <div>
                <span className="block font-medium text-slate-200 text-xs">
                  Адаптивный 1€ фильтр (Zero-Latency)
                </span>
                <span className="text-[11px] text-slate-400">
                  Мгновенный отклик на быструю речь/моргания и подавление дрожи в покое
                </span>
              </div>
              <label className="relative inline-flex items-center cursor-pointer shrink-0">
                <input
                  type="checkbox"
                  checked={adaptiveFiltering}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setAdaptiveFiltering(checked);
                    if (tracker) tracker.config.adaptiveFiltering = checked;
                    try {
                      localStorage.setItem('faceit_tracker_adaptive', String(checked));
                    } catch {}
                  }}
                  className="sr-only peer"
                />
                <div className="w-9 h-5 bg-slate-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-cyan-500"></div>
              </label>
            </div>
          </div>

          {/* Target FPS */}
          <div className="flex items-center justify-between">
            <span className="text-slate-300 font-medium">Целевая частота (FPS):</span>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setForm({ ...form, rateLimitFps: 30 })}
                className={`px-3 py-1 rounded-lg font-mono text-xs font-semibold transition ${
                  form.rateLimitFps === 30
                    ? 'bg-cyan-500 text-white shadow-sm shadow-cyan-900/40'
                    : 'bg-slate-800 text-slate-400 hover:text-white'
                }`}
              >
                30 FPS
              </button>
              <button
                type="button"
                onClick={() => setForm({ ...form, rateLimitFps: 60 })}
                className={`px-3 py-1 rounded-lg font-mono text-xs font-semibold transition ${
                  form.rateLimitFps === 60
                    ? 'bg-cyan-500 text-white shadow-sm shadow-cyan-900/40'
                    : 'bg-slate-800 text-slate-400 hover:text-white'
                }`}
              >
                60 FPS
              </button>
            </div>
          </div>

          {/* Test Ping and UDP Socket Restore Section */}
          <div className="p-3 bg-slate-950/70 border border-slate-800 rounded-xl space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-slate-300">Связь и UDP сокет:</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleRestoreConnection}
                  disabled={isTesting}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 font-medium text-xs transition active:scale-95 disabled:opacity-50"
                  title="Пересоздать UDP сокет и выполнить синхронизацию с Blender"
                >
                  <RefreshCw className={`w-3 h-3 ${isTesting ? 'animate-spin' : ''}`} />
                  <span>{isTesting ? 'Сброс...' : 'Сброс / Reconnect'}</span>
                </button>
                <button
                  type="button"
                  onClick={handleTestConnection}
                  disabled={isTesting}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 font-medium text-xs transition active:scale-95 disabled:opacity-50"
                >
                  {isTesting ? 'Отправка...' : 'Тестовый пакет'}
                </button>
              </div>
            </div>

            {testResult && (
              <div
                className={`p-2.5 rounded-lg text-[11px] leading-relaxed flex items-start gap-2 ${
                  testResult.success
                    ? 'bg-emerald-500/15 border border-emerald-500/40 text-emerald-300'
                    : 'bg-rose-500/15 border border-rose-500/40 text-rose-300'
                }`}
              >
                {testResult.success ? (
                  <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                )}
                <span>{testResult.message}</span>
              </div>
            )}
          </div>
        </div>

        {/* Modal Actions Footer */}
        <div className="flex items-center gap-2 mt-4 pt-3 border-t border-slate-800 shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium text-xs transition"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="flex-1 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-xs shadow-lg shadow-cyan-900/40 transition active:scale-95 flex items-center justify-center gap-1.5"
          >
            <Check className="w-3.5 h-3.5" />
            <span>Сохранить настройки</span>
          </button>
        </div>
      </div>
    </div>
  );
};
