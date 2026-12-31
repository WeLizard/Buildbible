import React, { useEffect, useRef, useState } from 'react';
import { Search, X } from 'lucide-react';
import { FACECAP_SHAPES, CATEGORY_LABELS } from '../services/arkitShapes';
import type { FaceTracker } from '../services/faceTracker';
import { shapeRegion, type AmplitudeSettings } from '../services/amplitude';
import { OPENXR_SHAPES, OPENXR_CATEGORY_LABELS, type Tongue5DofMetrics } from '../services/openxrShapes';
import { AmplitudePanel, GainControl } from './AmplitudePanel';
import { OpenXrPanel } from './OpenXrPanel';
import './channels.css';

interface BlendshapesPanelProps {
  weights: number[];
  openxrWeights: number[];
  tongueMetrics?: Tongue5DofMetrics;
  tracker: FaceTracker;
  activeIndices?: Set<number>;
}

function channelGroups(shapes: { category: string }[], labels: Record<string, { ru: string }>) {
  return Object.entries(labels).map(([id, label]) => ({
    id,
    title: label.ru + ' (' + shapes.filter(shape => shape.category === id).length + ')',
  }));
}

const ARKIT_GROUPS = channelGroups(FACECAP_SHAPES, CATEGORY_LABELS);
const OPENXR_GROUPS = channelGroups(OPENXR_SHAPES, OPENXR_CATEGORY_LABELS);

export const BlendshapesPanel: React.FC<BlendshapesPanelProps> = ({ weights, openxrWeights, tongueMetrics, tracker }) => {
  const [openXr, setOpenXr] = useState(false);
  const [amplitude, setAmplitude] = useState(tracker.config.amplitude);
  const [saved, setSaved] = useState(true);
  const [category, setCategory] = useState('all');
  const [search, setSearch] = useState('');
  const [inspected, setInspected] = useState<number | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const meters = useRef<HTMLDivElement>(null);

  function updateAmplitude(value: AmplitudeSettings) {
    setSaved(tracker.setAmplitude(value));
    setAmplitude(tracker.config.amplitude);
  }

  function switchFormat(next: boolean) {
    if (next === openXr) return;
    setOpenXr(next);
    setCategory('all');
    setSearch('');
    setInspected(null);
  }

  useEffect(() => { meters.current?.scrollTo(0, 0); }, [openXr, category, search]);
  useEffect(() => {
    if (inspected !== null && !dialog.current?.open) dialog.current?.showModal();
  }, [inspected]);

  const shapes = openXr ? OPENXR_SHAPES : FACECAP_SHAPES;
  const groups = openXr ? OPENXR_GROUPS : ARKIT_GROUPS;
  const values = openXr ? openxrWeights : weights;
  const query = search.trim().toLowerCase();
  const activeCount = values.filter(value => value > 0.08).length;
  const channel = shapes.find(shape => shape.index === inspected);
  const arkitChannel = channel && !openXr ? FACECAP_SHAPES[channel.index] : undefined;
  const visible = shapes.filter(shape =>
    (category === 'all' || shape.category === category) &&
    (!query || [shape.name, shape.labelRu, 'enumName' in shape ? shape.enumName : '']
      .some(name => name.toLowerCase().includes(query)) || String(shape.index) === query));

  function resetChannel() {
    if (!arkitChannel) return;
    updateAmplitude({ ...amplitude, channels: { ...amplitude.channels, [arkitChannel.name]: 1 } });
  }

  return (
    <section className="k-panel fc-channels" aria-labelledby="fc-channels-heading">
      <header className="k-panel-head fc-channels-head">
        <h2 id="fc-channels-heading">Амплитуда мимики</h2>
        <div className="fc-channel-options" role="group" aria-label="Формат каналов">
          <button type="button" className="k-btn is-small" aria-pressed={!openXr}
            title="Face Cap OSC /W" onClick={() => switchFormat(false)}>52 ARKit</button>
          <button type="button" className="k-btn is-small" aria-pressed={openXr}
            title="OpenXR OSC /XR/W" onClick={() => switchFormat(true)}>68 OpenXR</button>
        </div>
      </header>

      <div className="fc-channels-controls">
        <AmplitudePanel tracker={tracker} settings={amplitude} onChange={updateAmplitude} />
        {!saved && <p className="fc-channel-warning" role="status">Браузер не сохранил настройки. До перезагрузки они действуют.</p>}
        {openXr && <OpenXrPanel openxrWeights={openxrWeights} tongueMetrics={tongueMetrics} />}
        <div className="fc-channel-toolbar">
          <span>
            Активно: <strong>{activeCount}</strong>
            {!openXr && (weights[51] || 0) > 0.12 && <span className="fc-channel-tongue"> · Язык {Math.round(weights[51] * 100)}%</span>}
          </span>
          <details className="fc-channel-search">
            <summary><Search size={13} aria-hidden="true" /> Поиск{query ? ' · фильтр' : ''}</summary>
            <div>
              <input aria-label="Поиск канала" placeholder="Имя или номер канала" value={search}
                onChange={event => setSearch(event.target.value)} />
              {search && <button className="k-btn is-small" type="button" onClick={() => setSearch('')}>Очистить</button>}
            </div>
          </details>
        </div>
        <div className="fc-channel-options fc-channel-filter" role="group" aria-label="Область лица">
          <button className="k-btn is-small" type="button" aria-pressed={category === 'all'}
            onClick={() => setCategory('all')}>Все ({shapes.length})</button>
          {groups.map(group => (
            <button key={group.id} className="k-btn is-small" type="button" aria-pressed={category === group.id}
              onClick={() => setCategory(group.id)}>
              {group.title}
            </button>
          ))}
        </div>
      </div>

      <div className="fc-channel-list" role="region" aria-label="Каналы мимики" tabIndex={0} ref={meters}>
        {visible.map(shape => {
          const rawValue = values[shape.index] ?? 0;
          const value = Number.isFinite(rawValue) ? Math.min(1, Math.max(0, rawValue)) : 0;
          const name = 'enumName' in shape ? shape.enumName : shape.name;
          const gain = openXr ? 1 : amplitude.channels[shape.name] ?? 1;
          const isTongue = shape.category === 'tongue' || (!openXr && shape.index === 51);
          return (
            <button type="button" key={shape.index} className="fc-channel-row"
              data-tone={isTongue ? 'tongue' : value >= 0.55 ? 'strong' : 'normal'}
              aria-label={shape.labelRu + ', ' + name + ', ' + value.toFixed(2) + '. Открыть канал'}
              title={shape.labelRu + ' · ' + name} onClick={() => setInspected(shape.index)}>
              <span className="fc-channel-index">{shape.index}</span>
              <span className="fc-channel-name">{name}{gain !== 1 && <small> ×{gain}</small>}</span>
              <span className="fc-channel-meter" aria-hidden="true" data-idle={value === 0 || undefined}>
                <span style={{ width: value * 100 + '%' }} />
              </span>
              <span className="fc-channel-value">{value.toFixed(2)}</span>
            </button>
          );
        })}
        {visible.length === 0 && <p className="fc-channel-empty">Каналы не найдены.</p>}
      </div>

      {channel && (
        <dialog ref={dialog} className="k-panel fc-channel-dialog" aria-labelledby="fc-channel-dialog-heading"
          onClose={() => setInspected(null)}>
          <div className="fc-channel-dialog-head">
            <h3 id="fc-channel-dialog-heading">{'enumName' in channel ? channel.enumName : channel.name}</h3>
            <button type="button" className="k-btn is-small" aria-label="Закрыть"
              onClick={() => dialog.current?.close()}><X size={15} /></button>
          </div>
          <dl>
            <dt>Канал</dt><dd>{channel.labelRu}</dd>
            <dt>OSC</dt><dd><code>{openXr ? '/XR/W' : '/W'} {channel.index} {(values[channel.index] ?? 0).toFixed(3)}</code></dd>
            {arkitChannel && <><dt>MediaPipe</dt><dd>{arkitChannel.mediapipeName}</dd></>}
            <dt>Описание</dt><dd>{channel.description}</dd>
          </dl>
          {arkitChannel && (
            <div className="fc-channel-dialog-gain">
              <GainControl label="Коэффициент канала" value={amplitude.channels[arkitChannel.name] ?? 1}
                onChange={value => updateAmplitude({ ...amplitude, channels: { ...amplitude.channels, [arkitChannel.name]: value } })} />
              <p>Итоговый коэффициент {(amplitude.overall * (amplitude.regions[shapeRegion(arkitChannel.index)] ?? 1) * (amplitude.channels[arkitChannel.name] ?? 1)).toFixed(2)}×. Выход ограничен единицей.</p>
              <button className="k-btn is-small" type="button" onClick={resetChannel}>Сброс канала ×1</button>
            </div>
          )}
        </dialog>
      )}
    </section>
  );
};
