import { useEffect, useId, useMemo, useState, type PointerEvent, type ReactNode } from 'react';
import { ChevronDown, Pause, Play, RefreshCw, RotateCcw, X } from 'lucide-react';
import type { NetworkBridge, NetworkSample } from '../services/networkBridge';
import './network.css';

interface NetworkJitterGraphProps {
  bridge: NetworkBridge;
  isStreaming: boolean;
  onClose?: () => void;
}

type View = 'both' | 'latency' | 'jitter';
const VIEWS: [View, string][] = [['both', 'Оба графика'], ['latency', 'Задержка'], ['jitter', 'Джиттер']];
const LEFT = 30, RIGHT = 474, TOP = 12, BOTTOM = 103, WIDTH = 480;
const STEPS = [0, .25, .5, .75, 1];
const GUIDES = [[1000 / 60, '60 FPS'], [1000 / 30, '30 FPS'], [50, '50 мс']] as const;
const STATUS = { ok: 'Принят мостом', spike: 'Скачок', dropped: 'Пропущен' };
const decimal = (n: number) => n.toFixed(1).replace('.', ',');
const ms = (n: number) => `${decimal(n)} мс`;
const percent = (n: number) => `${decimal(n)}%`;
const read = (bridge: NetworkBridge) => ({ samples: [...bridge.samples], summary: { ...bridge.stats } });

function graphOf(samples: NetworkSample[]) {
  const points = [...samples].sort((a, b) => a.timestamp - b.timestamp);
  const valid = points.filter(p => p.status !== 'dropped');
  const start = points[0]?.timestamp ?? 0;
  const duration = (points.at(-1)?.timestamp ?? start) - start;
  const peak = valid.reduce((max, p) => Math.max(max, p.latencyMs, p.jitterMs), 0);
  const step = peak <= 5 ? .5 : peak <= 20 ? 2 : peak <= 50 ? 5 : 10;
  const scale = Math.max(1, Math.ceil(peak / step) * step);
  const x = (p: NetworkSample) => duration > 0 ? LEFT + ((p.timestamp - start) / duration) * (RIGHT - LEFT) : RIGHT;
  const y = (value: number) => BOTTOM - Math.max(0, Math.min(1, value / scale)) * (BOTTOM - TOP);
  function path(field: 'latencyMs' | 'jitterMs') {
    let drawing = false;
    return points.map(p => {
      if (p.status === 'dropped') { drawing = false; return ''; }
      const point = `${drawing ? 'L' : 'M'}${x(p).toFixed(2)},${y(p[field]).toFixed(2)}`;
      drawing = true;
      return point;
    }).join(' ');
  }
  // A move-to without a following line paints nothing. Mark isolated successes
  // without interpolating across missing frames.
  const isolated = points.filter((p, i) => p.status !== 'dropped' &&
    (!i || points[i - 1].status === 'dropped') &&
    (i === points.length - 1 || points[i + 1].status === 'dropped'));
  return { points, valid, isolated, duration, scale, x, y, latency: path('latencyMs'), jitter: path('jitterMs') };
}

function Meter({ label, value, max, tone, note }: {
  label: string; value?: number; max: number; tone: string; note?: ReactNode;
}) {
  return <div className={`osc-meter osc-${tone}`}>
    <div className="osc-meter-label"><span>{label}</span><strong>{value === undefined ? '—' : tone === 'stable' ? `${value}%` : ms(value)}</strong></div>
    <div className="osc-meter-track" aria-hidden="true"><i style={{ width: `${value === undefined ? 0 : Math.max(0, Math.min(100, 100 * value / max))}%` }} /></div>
    {note && <div className="osc-meter-note">{note}</div>}
  </div>;
}

export function NetworkJitterGraph({ bridge, isStreaming, onClose }: NetworkJitterGraphProps) {
  const heading = useId();
  const details = useId();
  const [snapshot, setSnapshot] = useState(() => read(bridge));
  const [paused, setPaused] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [view, setView] = useState<View>('both');
  const [hovered, setHovered] = useState<number>();
  const [reconnecting, setReconnecting] = useState(false);
  const [feedback, setFeedback] = useState('');

  useEffect(() => {
    if (paused) return;
    setSnapshot(read(bridge));
    let frame: number | undefined;
    const update = () => {
      if (frame !== undefined) return;
      frame = requestAnimationFrame(() => { frame = undefined; setSnapshot(read(bridge)); });
    };
    bridge.onSampleCallback = update;
    return () => {
      if (frame !== undefined) cancelAnimationFrame(frame);
      if (bridge.onSampleCallback === update) bridge.onSampleCallback = undefined;
    };
  }, [bridge, paused]);

  const graph = useMemo(() => graphOf(snapshot.samples), [snapshot.samples]);
  const { summary } = snapshot;
  const latest = graph.valid.at(-1);
  const hasSamples = graph.points.length > 0;
  const hasTraffic = hasSamples || summary.packetsSent + summary.packetsDropped > 0;
  const selected = graph.points.find(p => p.id === hovered);
  const active = !paused && isStreaming && summary.status === 'connected' &&
    summary.packetLossDurationMs < 3000 && latest !== undefined;
  const restoring = reconnecting || summary.isReconnecting;
  const chartMode = view === 'both' ? 'Задержка и джиттер' : view === 'latency' ? 'Задержка' : 'Джиттер';

  function move(event: PointerEvent<SVGSVGElement>) {
    if (!graph.points.length) return;
    const box = event.currentTarget.getBoundingClientRect();
    const position = (event.clientX - box.left) * WIDTH / box.width;
    const sample = graph.points.reduce((nearest, p) => Math.abs(graph.x(p) - position) < Math.abs(graph.x(nearest) - position) ? p : nearest);
    setHovered(sample.id);
  }

  async function restore() {
    if (restoring) return;
    setFeedback('');
    setReconnecting(true);
    try {
      const ok = await bridge.restoreUdpConnection('Ручной перезапуск из графика');
      setFeedback(ok ? 'Соединение с мостом отвечает.' : bridge.stats.errorMessage || 'Запусти передачу OSC и повтори.');
      if (!paused) setSnapshot(read(bridge));
    } catch (error) {
      setFeedback(error instanceof Error ? error.message : 'Не удалось восстановить UDP.');
    } finally { setReconnecting(false); }
  }

  function clear() {
    bridge.clearHistory();
    setSnapshot(read(bridge));
    setHovered(undefined);
    setFeedback('');
  }

  return <section className="osc-panel" aria-labelledby={heading}>
    <header className="osc-head">
      <h3 id={heading}>Сетевая задержка и стабильность OSC</h3>
      <div className="flex shrink-0 items-center gap-1">
        <button type="button" className="k-btn osc-icon" aria-expanded={expanded} aria-controls={details}
          aria-label={expanded ? 'Свернуть телеметрию' : 'Развернуть телеметрию'} title="Подробная телеметрия"
          onClick={() => setExpanded(!expanded)}><ChevronDown size={16} className={expanded ? 'rotate-180' : ''} /></button>
        {onClose && <button type="button" className="k-btn osc-icon" aria-label="Закрыть график" title="Закрыть график" onClick={onClose}><X size={15} /></button>}
      </div>
    </header>

    <div className="osc-body">
      <div className="osc-legend">
        <span className={active ? 'osc-status osc-live' : 'osc-status'}>{paused ? 'Пауза' : active ? 'Поток активен' : 'Ожидание'}</span>
        <span className="osc-latency"><i />Задержка (RTT)</span>
        <span className="osc-jitter"><i />Джиттер</span>
      </div>
      <div className="osc-chart">
        <svg className="osc-plot" viewBox="0 0 480 110" preserveAspectRatio="none" role="img" aria-label={chartMode}
          onPointerMove={move} onPointerLeave={() => setHovered(undefined)}>
          {STEPS.map(p => <g key={p}>
            <line className="osc-grid" x1={LEFT} x2={RIGHT} y1={TOP + p * (BOTTOM - TOP)} y2={TOP + p * (BOTTOM - TOP)} />
            <line className="osc-grid" x1={LEFT + p * (RIGHT - LEFT)} x2={LEFT + p * (RIGHT - LEFT)} y1={TOP} y2={BOTTOM} />
            {latest && (p === 0 || p === .5 || p === 1) && <text x={LEFT - 5} y={TOP + p * (BOTTOM - TOP) + 3} textAnchor="end">{Number((graph.scale * (1 - p)).toFixed(1))}</text>}
          </g>)}
          {latest && <text x="3" y="7">мс</text>}
          {expanded && latest && GUIDES.filter(([value]) => value <= graph.scale).map(([value, label]) => <g key={label}>
            <line className="osc-guide" x1={LEFT} x2={RIGHT} y1={graph.y(value)} y2={graph.y(value)} />
            <text x={RIGHT - 2} y={graph.y(value) - 3} textAnchor="end">{label}</text>
          </g>)}
          {view !== 'jitter' && <path className="osc-line osc-latency" d={graph.latency} />}
          {view !== 'latency' && <path className="osc-line osc-jitter" d={graph.jitter} />}
          {graph.isolated.map(point => <g key={point.id}>
            {view !== 'jitter' && <circle className="osc-point osc-latency" cx={graph.x(point)} cy={graph.y(point.latencyMs)} r="2" />}
            {view !== 'latency' && <circle className="osc-point osc-jitter" cx={graph.x(point)} cy={graph.y(point.jitterMs)} r="2" />}
          </g>)}
          {graph.points.filter(p => p.status !== 'ok').map(p => <line key={p.id} className={`osc-event osc-${p.status}`}
            x1={graph.x(p)} x2={graph.x(p)} y1={TOP} y2={TOP + 6}><title>{STATUS[p.status]}</title></line>)}
          {selected && <line className="osc-crosshair" x1={graph.x(selected)} x2={graph.x(selected)} y1={TOP} y2={BOTTOM} />}
        </svg>
        {!hasSamples && <span className="osc-empty">{isStreaming ? 'Ждём измерения задержки OSC' : 'Запусти передачу OSC, чтобы увидеть измерения'}</span>}
        {selected && <div className="osc-tooltip">
          <strong>Пакет №{selected.id} · {STATUS[selected.status]}</strong>
          {selected.status !== 'dropped' && <span>RTT {ms(selected.latencyMs)} · джиттер {ms(selected.jitterMs)}</span>}
          <span>Интервал {ms(selected.frameIntervalMs)} · стабильность {selected.stabilityScore}%</span>
        </div>}
      </div>
      <div className="osc-time" aria-hidden="true">{graph.duration > 0 && STEPS.map(p => <span key={p}>{p === 0 ? '0 с' : `${decimal(graph.duration * p / 1000)} с`}</span>)}</div>

      <div className="osc-meters">
        <Meter label="Задержка (RTT)" value={latest?.latencyMs} max={graph.scale} tone="latency"
          note={latest && <><span>Мин. {ms(summary.minLatencyMs)}</span><span>Макс. {ms(summary.maxLatencyMs)}</span></>} />
        <Meter label="Джиттер (RFC 3550)" value={latest?.jitterMs} max={graph.scale} tone="jitter" />
        <Meter label="Стабильность" value={hasSamples ? summary.stabilityScore : undefined} max={100} tone="stable" />
      </div>
      <div className="osc-loss" title="Пропуски отправки в мост BuildBible, включая занятый запрос. Доставку UDP до Blender измерить нельзя."><span>Пропуски / Поток</span><strong>{hasTraffic ? `${percent(summary.dropRatePercent)} · ${summary.fps} FPS · ${summary.dataRateKbps} кбит/с` : '—'}</strong></div>

      {feedback && <p className="osc-feedback" role="status">{feedback}</p>}
      {isStreaming && summary.packetLossDurationMs >= 3000 && <p className="osc-feedback">Пропуски отправки {decimal(summary.packetLossDurationMs / 1000)} с. Можно восстановить UDP вручную.</p>}
      <div className="osc-actions">
        <button type="button" className="k-btn" onClick={restore} disabled={restoring} title="Восстановить соединение с Blender">
          <RefreshCw size={14} className={restoring ? 'motion-safe:animate-spin' : ''} />{restoring ? 'Восстановление…' : 'Восстановить UDP'}
        </button>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className="k-btn" aria-pressed={paused} title={paused ? 'Возобновить график' : 'Пауза графика'} onClick={() => setPaused(!paused)}>
            {paused ? <Play size={14} /> : <Pause size={14} />}{paused ? 'Пуск' : 'Пауза'}
          </button>
          <button type="button" className="k-btn" onClick={clear} title="Очистить историю измерений"><RotateCcw size={14} />Очистить</button>
        </div>
      </div>

      <div className="osc-details" id={details} hidden={!expanded}>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Линии графика">
          {VIEWS.map(([id, label]) => <button key={id} type="button" className="k-btn" aria-pressed={view === id} onClick={() => setView(id)}>{label}</button>)}
        </div>
        {hasSamples && <p>{summary.qualityLabelRu}. {summary.qualityDescriptionRu}</p>}
        <dl>
          <dt>Целевой интервал</dt><dd>{ms(1000 / bridge.settings.rateLimitFps)} · {bridge.settings.rateLimitFps} FPS</dd>
          <dt>Тип упаковки</dt><dd>{bridge.settings.useBundle ? 'OSC #bundle' : 'Отдельные сообщения OSC'}</dd>
          <dt>Адресат Blender</dt><dd>{bridge.settings.targetHost}:{bridge.settings.targetPort}</dd>
          <dt>Восстановления</dt><dd>{hasTraffic || summary.reconnectCount ? summary.reconnectCount : '—'}</dd>
          <dt>RTT в среднем</dt><dd>{latest ? ms(summary.avgLatencyMs) : '—'}</dd>
          <dt>Джиттер средний / пик</dt><dd>{latest ? `${ms(summary.avgJitterMs)} / ${ms(summary.maxJitterMs)}` : '—'}</dd>
          <dt>Отправлено / пропущено</dt><dd>{hasTraffic ? `${summary.packetsSent} / ${summary.packetsDropped}` : '—'}</dd>
        </dl>
      </div>
    </div>
  </section>;
}
