import { type BridgeSettings } from './networkBridge';

export interface NetworkPreset {
  id: string;
  name: string;
  description: string;
  settings: BridgeSettings;
  smoothing: number;
  isBuiltIn?: boolean;
  createdAt: number;
  updatedAt: number;
}

export const STORAGE_KEY_PRESETS = 'faceit_network_presets';
export const STORAGE_KEY_ACTIVE_PRESET = 'faceit_active_preset_id';

export const DEFAULT_PRESETS: NetworkPreset[] = [
  {
    id: 'preset-local-dev',
    name: 'Local Dev',
    description: '127.0.0.1:9001 (Blender на этом же компьютере)',
    settings: {
      mode: 'backend_udp',
      targetHost: '127.0.0.1',
      targetPort: 9001,
      pythonBridgePort: 8080,
      useBundle: true,
      rateLimitFps: 60,
    },
    smoothing: 0.25,
    isBuiltIn: true,
    createdAt: 1710000000000,
    updatedAt: 1710000000000,
  },
  {
    id: 'preset-studio-wifi',
    name: 'Studio WiFi',
    description: '192.168.1.150:9001 (Студийная локальная сеть Wi-Fi)',
    settings: {
      mode: 'backend_udp',
      targetHost: '192.168.1.150',
      targetPort: 9001,
      pythonBridgePort: 8080,
      useBundle: true,
      rateLimitFps: 60,
    },
    smoothing: 0.4,
    isBuiltIn: true,
    createdAt: 1710000000001,
    updatedAt: 1710000000001,
  },
  {
    id: 'preset-remote-pc',
    name: 'Remote PC',
    description: '192.168.1.100:8080 (Python Bridge HTTP ретранслятор)',
    settings: {
      mode: 'python_bridge_http',
      targetHost: '192.168.1.100',
      targetPort: 9001,
      pythonBridgePort: 8080,
      useBundle: true,
      rateLimitFps: 30,
    },
    smoothing: 0.45,
    isBuiltIn: true,
    createdAt: 1710000000002,
    updatedAt: 1710000000002,
  },
  {
    id: 'preset-cinematic',
    name: 'Cinematic 60',
    description: '127.0.0.1:9001 (Максимальная плавность 65% для чистого мокапа)',
    settings: {
      mode: 'backend_udp',
      targetHost: '127.0.0.1',
      targetPort: 9001,
      pythonBridgePort: 8080,
      useBundle: true,
      rateLimitFps: 60,
    },
    smoothing: 0.65,
    isBuiltIn: true,
    createdAt: 1710000000003,
    updatedAt: 1710000000003,
  },
];

/**
 * Load all presets from localStorage, falling back to defaults
 */
export function loadPresets(): NetworkPreset[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY_PRESETS);
    if (!raw) {
      savePresets(DEFAULT_PRESETS);
      return DEFAULT_PRESETS;
    }
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed) || parsed.length === 0) {
      savePresets(DEFAULT_PRESETS);
      return DEFAULT_PRESETS;
    }

    // Merge default presets in case new built-ins were introduced
    const existingIds = new Set(parsed.map((p) => p.id));
    const merged = [...parsed];
    for (const def of DEFAULT_PRESETS) {
      if (!existingIds.has(def.id)) {
        merged.push(def);
      }
    }
    return merged;
  } catch (err) {
    console.error('Failed to load presets from localStorage', err);
    return DEFAULT_PRESETS;
  }
}

/**
 * Save presets array to localStorage
 */
export function savePresets(presets: NetworkPreset[]): void {
  try {
    localStorage.setItem(STORAGE_KEY_PRESETS, JSON.stringify(presets));
  } catch (err) {
    console.error('Failed to save presets to localStorage', err);
  }
}

/**
 * Get active preset ID
 */
export function getActivePresetId(): string {
  try {
    return localStorage.getItem(STORAGE_KEY_ACTIVE_PRESET) || DEFAULT_PRESETS[0].id;
  } catch {
    return DEFAULT_PRESETS[0].id;
  }
}

/**
 * Set active preset ID
 */
export function setActivePresetId(id: string): void {
  try {
    localStorage.setItem(STORAGE_KEY_ACTIVE_PRESET, id);
  } catch {
    // ignore
  }
}

/**
 * Check whether a preset matches the current form state and smoothing
 */
export function isPresetMatching(
  preset: NetworkPreset,
  form: BridgeSettings,
  smoothing: number
): boolean {
  return (
    preset.settings.targetHost === form.targetHost &&
    preset.settings.targetPort === form.targetPort &&
    preset.settings.mode === form.mode &&
    preset.settings.useBundle === form.useBundle &&
    preset.settings.rateLimitFps === form.rateLimitFps &&
    (preset.settings.pythonBridgePort || 8080) === (form.pythonBridgePort || 8080) &&
    Math.abs(preset.smoothing - smoothing) < 0.01
  );
}

/**
 * Create a new custom preset
 */
export function createPreset(
  name: string,
  description: string,
  settings: BridgeSettings,
  smoothing: number
): NetworkPreset {
  const now = Date.now();
  const id = `preset-${now}-${Math.random().toString(36).substring(2, 7)}`;
  return {
    id,
    name: name.trim() || `Profile ${new Date().toLocaleTimeString()}`,
    description: description.trim() || `${settings.targetHost}:${settings.targetPort} (${settings.mode})`,
    settings: { ...settings },
    smoothing: Math.round(smoothing * 100) / 100,
    isBuiltIn: false,
    createdAt: now,
    updatedAt: now,
  };
}

/**
 * Export presets to clean JSON
 */
export function exportPresetsJson(presets: NetworkPreset[]): string {
  return JSON.stringify(presets, null, 2);
}

/**
 * Import presets from JSON string
 */
export function importPresetsJson(jsonStr: string): {
  success: boolean;
  presets?: NetworkPreset[];
  message: string;
} {
  try {
    const data = JSON.parse(jsonStr);
    if (!Array.isArray(data)) {
      return { success: false, message: 'JSON должен содержать массив профилей' };
    }

    const validPresets: NetworkPreset[] = [];
    for (const item of data) {
      if (item && typeof item === 'object' && item.name && item.settings && item.settings.targetHost) {
        validPresets.push({
          id: item.id || `preset-${Date.now()}-${Math.random().toString(36).substring(2, 6)}`,
          name: String(item.name).slice(0, 40),
          description: String(item.description || '').slice(0, 100),
          settings: {
            mode: item.settings.mode === 'python_bridge_http' ? 'python_bridge_http' : item.settings.mode === 'websocket' ? 'websocket' : 'backend_udp',
            targetHost: String(item.settings.targetHost || '127.0.0.1'),
            targetPort: Number(item.settings.targetPort) || 9001,
            pythonBridgePort: Number(item.settings.pythonBridgePort) || 8080,
            useBundle: item.settings.useBundle !== false,
            rateLimitFps: item.settings.rateLimitFps === 30 ? 30 : 60,
          },
          smoothing: typeof item.smoothing === 'number' ? Math.max(0, Math.min(0.85, item.smoothing)) : 0.3,
          isBuiltIn: false,
          createdAt: Number(item.createdAt) || Date.now(),
          updatedAt: Date.now(),
        });
      }
    }

    if (validPresets.length === 0) {
      return { success: false, message: 'В файле не найдено корректных профилей' };
    }

    return {
      success: true,
      presets: validPresets,
      message: `Успешно импортировано профилей: ${validPresets.length}`,
    };
  } catch (err: unknown) {
    return {
      success: false,
      message: `Ошибка парсинга JSON: ${err instanceof Error ? err.message : String(err)}`,
    };
  }
}
