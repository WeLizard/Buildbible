import React, { useState } from 'react';
import type { FaceTracker } from '../services/faceTracker';
import { amplitudePreset, defaultAmplitude, REGION_LABELS, type AmplitudeSettings, type Region } from '../services/amplitude';

export function GainControl({ label, value, onChange }: { label: string; value: number; onChange: (value: number) => void }) {
  return (
    <div className="fc-gain">
      <span>{label}</span>
      <input aria-label={label} type="range" min="0" max="3" step="0.05" value={value}
        style={{ backgroundSize: value / 3 * 100 + '% 100%' }} onChange={event => onChange(Number(event.target.value))} />
      <input aria-label={label + ': коэффициент'} type="number" min="0" max="3" step="0.05" value={value}
        onChange={event => { if (event.target.value !== '') onChange(Number(event.target.value)); }} />
    </div>
  );
}

const PRESETS = [
  { id: 'restrained', label: 'Сдержанно', gain: 0.65 },
  { id: 'natural', label: 'Естественно', gain: 1 },
  { id: 'cartoon', label: 'Мультяшно', gain: 1.5 },
] as const;

export const AmplitudePanel: React.FC<{ tracker: FaceTracker; settings: AmplitudeSettings; onChange: (value: AmplitudeSettings) => void }> = ({ tracker, settings, onChange }) => {
  const [needsCenter, setNeedsCenter] = useState(false);

  function changeSettings(value: AmplitudeSettings) {
    if (settings.geometry !== value.geometry) {
      tracker.resetCalibration();
      setNeedsCenter(true);
    }
    onChange(value);
  }

  const hasOverrides = settings.geometry || settings.curves ||
    Object.values(settings.regions).some(value => value !== 1) ||
    Object.values(settings.channels).some(value => value !== 1);

  return (
    <section className="fc-amplitude" aria-label="Коэффициенты мимики">
      <div className="fc-channel-options" role="group" aria-label="Пресеты амплитуды">
        {PRESETS.map(preset => (
          <button key={preset.id} type="button" className="k-btn is-small"
            aria-pressed={!hasOverrides && settings.overall === preset.gain}
            title="Устанавливает общую амплитуду и сбрасывает частные коэффициенты"
            onClick={() => changeSettings(amplitudePreset(preset.id))}>
            {preset.label} ×{preset.gain}
          </button>
        ))}
      </div>
      <GainControl label="Общая амплитуда" value={settings.overall} onChange={overall => onChange({ ...settings, overall })} />
      <details className="fc-channel-more">
        <summary>Области и режим</summary>
        <div className="fc-channel-more-body">
          {(Object.keys(REGION_LABELS) as Region[]).map(region => (
            <GainControl key={region} label={REGION_LABELS[region]} value={settings.regions[region] ?? 1}
              onChange={value => onChange({ ...settings, regions: { ...settings.regions, [region]: value } })} />
          ))}
          <label><input type="checkbox" checked={settings.curves}
            onChange={event => onChange({ ...settings, curves: event.target.checked })} /> Нелинейная выразительность</label>
          <label><input type="checkbox" checked={settings.geometry}
            onChange={event => changeSettings({ ...settings, geometry: event.target.checked })} /> Геометрия лица для челюсти и взгляда</label>
          <p>Общий × область × канал. Нажми канал, чтобы изменить его коэффициент. Выход ограничен диапазоном 0…1.</p>
          <button type="button" className="k-btn is-small" onClick={() => changeSettings(defaultAmplitude())}>Сброс всех настроек</button>
        </div>
      </details>
      {needsCenter && (
        <p className="fc-channel-warning" role="status">
          Геометрия изменилась. Расслабь лицо и закрой рот.
          {' '}<button type="button" className="k-link"
            onClick={() => { tracker.calibrateNeutralPose(); setNeedsCenter(false); }}>Центр сейчас</button>
        </p>
      )}
    </section>
  );
};
