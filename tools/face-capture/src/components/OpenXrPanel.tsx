import React from 'react';
import { OPENXR_IDX, type Tongue5DofMetrics } from '../services/openxrShapes';

interface OpenXrPanelProps {
  openxrWeights: number[];
  tongueMetrics?: Tongue5DofMetrics;
}

export const OpenXrPanel: React.FC<OpenXrPanelProps> = ({ openxrWeights, tongueMetrics }) => {
  const out = openxrWeights[OPENXR_IDX.TONGUE_OUT] ?? tongueMetrics?.out ?? 0;
  const left = openxrWeights[OPENXR_IDX.TONGUE_LEFT] ?? tongueMetrics?.left ?? 0;
  const right = openxrWeights[OPENXR_IDX.TONGUE_RIGHT] ?? tongueMetrics?.right ?? 0;
  const up = openxrWeights[OPENXR_IDX.TONGUE_UP] ?? tongueMetrics?.up ?? 0;
  const down = openxrWeights[OPENXR_IDX.TONGUE_DOWN] ?? tongueMetrics?.down ?? 0;
  const source = tongueMetrics?.source;
  const confidence = Math.round((tongueMetrics?.confidence ?? 0) * 100);
  const axes = [
    { label: 'Наружу', value: out }, { label: 'Влево', value: left },
    { label: 'Вправо', value: right }, { label: 'Вверх', value: up }, { label: 'Вниз', value: down },
  ];

  return (
    <details className="fc-channel-more fc-xr-details">
      <summary>Язык · 5 осей</summary>
      <div className="fc-xr-tongue">
        <div className="fc-xr-radar" aria-hidden="true">
          <span style={{
            left: 50 + 38 * Math.min(1, Math.max(-1, right - left)) + '%',
            top: 50 + 38 * Math.min(1, Math.max(-1, down - up)) + '%',
            opacity: axes.some(axis => axis.value > 0.05) ? 1 : 0.35,
            transform: 'translate(-50%, -50%) scale(' + (0.75 + out * 0.65) + ')',
          }} />
        </div>
        <div>
          <p>{source === 'glr-66' ? 'GLR · 66 точек' : source === 'optical-cv' ? 'Оптическая оценка' : 'Нет сигнала'} · {confidence}%</p>
          <dl>{axes.map(axis => (
            <div key={axis.label}><dt>{axis.label}</dt><dd>{axis.value.toFixed(2)}</dd></div>
          ))}</dl>
        </div>
      </div>
    </details>
  );
};
