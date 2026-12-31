import React, { useEffect, useState } from 'react';
import { Download, Play, Pause, Trash2, X, FolderInput } from 'lucide-react';
import { saveAsset, projectAssets, projectId } from '../services/buildbible';
import { liveTrack } from '../services/liveTrack';
import type { RecordedFrame } from '../services/networkBridge';
import { FACECAP_SHAPES } from '../services/arkitShapes';
import { OPENXR_SHAPES, arkit52ToOpenXr68 } from '../services/openxrShapes';

type ExportSchema = 'both' | 'arkit52' | 'openxr68';

interface RecordingDrawerProps {
  onPreview: (frame: RecordedFrame | null) => void;
  busy: boolean;
  recordedFrames: RecordedFrame[];
  isRecording: boolean;
  onToggleRecord: () => void | Promise<void>;
  onClear: () => void;
}

export const RecordingDrawer: React.FC<RecordingDrawerProps> = ({
  onPreview, busy,
  recordedFrames,
  isRecording,
  onToggleRecord,
  onClear,
}) => {
  const [exportSchema, setExportSchema] = useState<ExportSchema>('both');
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const last = recordedFrames.length - 1;

  useEffect(() => {
    setPlaying(false);
    setCursor(null);
    onPreview(null);
  }, [recordedFrames, isRecording, onPreview]);

  useEffect(() => {
    if (!playing || isRecording || !recordedFrames.length) return;
    let index = cursor !== null && cursor < last ? cursor : 0;
    const start = performance.now() - recordedFrames[index].timestamp;
    let request = 0;
    const play = (now: number) => {
      while (index < last && recordedFrames[index + 1].timestamp <= now - start) index++;
      setCursor(index);
      onPreview(recordedFrames[index]);
      if (index < last) request = requestAnimationFrame(play);
      else setPlaying(false);
    };
    request = requestAnimationFrame(play);
    return () => cancelAnimationFrame(request);
    // The effect owns the playhead until pause or a new take. Seeking pauses playback.
  }, [playing, recordedFrames, isRecording, onPreview, last]);

  const durationSec =
    recordedFrames.length > 0
      ? ((recordedFrames[last].timestamp - recordedFrames[0].timestamp) / 1000).toFixed(1)
      : '0.0';

  const playhead = isRecording ? last : cursor ?? 0;
  const elapsedMs = last < 0 ? 0 : (recordedFrames[playhead]?.timestamp ?? recordedFrames[0].timestamp) - recordedFrames[0].timestamp;

  const getFrameOpenXr = (f: RecordedFrame): number[] => {
    if (f.openxrWeights && f.openxrWeights.length === 68) {
      return f.openxrWeights;
    }
    return arkit52ToOpenXr68(f.weights);
  };

  const downloadJSON = () => {
    if (recordedFrames.length === 0) return;

    const data: Record<string, unknown> = {
      format:
        exportSchema === 'both'
          ? 'face_cap_arkit52_openxr68'
          : exportSchema === 'openxr68'
          ? 'openxr_android_face_tracking_68'
          : 'face_cap_osc',
      version: '2.0',
      exportedAt: new Date().toISOString(),
      fps: 60,
    };

    if (exportSchema === 'arkit52' || exportSchema === 'both') {
      data.shapes = FACECAP_SHAPES.map((s) => s.name);
    }
    if (exportSchema === 'openxr68' || exportSchema === 'both') {
      data.openxrShapes = OPENXR_SHAPES.map((s) => s.enumName);
    }

    data.frames = recordedFrames.map((f) => {
      const entry: Record<string, unknown> = {
        time: f.timestamp,
        rotation: f.rotation,
        engine: f.engine ?? 'mediapipe',
      };
      if (exportSchema === 'arkit52' || exportSchema === 'both') {
        entry.weights = f.weights;
      }
      if (exportSchema === 'openxr68' || exportSchema === 'both') {
        entry.openxrWeights = getFrameOpenXr(f);
      }
      if (typeof f.tongueConfidence === 'number') {
        entry.tongueConfidence = f.tongueConfidence;
      }
      return entry;
    });

    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `faceit_mocap_${exportSchema}_${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadCSV = () => {
    if (recordedFrames.length === 0) return;

    const headerCols = ['timestamp_ms', 'yaw', 'pitch', 'roll'];
    if (exportSchema === 'arkit52' || exportSchema === 'both') {
      headerCols.push(...FACECAP_SHAPES.map((s) => s.name));
    }
    if (exportSchema === 'openxr68' || exportSchema === 'both') {
      headerCols.push(...OPENXR_SHAPES.map((s) => `XR_${s.enumName}`));
    }

    const rows = recordedFrames.map((f) => {
      const cols = [
        f.timestamp.toFixed(1),
        f.rotation[0].toFixed(2),
        f.rotation[1].toFixed(2),
        f.rotation[2].toFixed(2),
      ];
      if (exportSchema === 'arkit52' || exportSchema === 'both') {
        cols.push(...f.weights.map((w) => w.toFixed(4)));
      }
      if (exportSchema === 'openxr68' || exportSchema === 'both') {
        cols.push(...getFrameOpenXr(f).map((w) => w.toFixed(4)));
      }
      return cols.join(',');
    });

    const csvContent = [headerCols.join(','), ...rows].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `faceit_mocap_${exportSchema}_${Date.now()}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="k-panel takes">
      <div className="k-panel-head">
        <h2>Запись дублей</h2>
        <button className="k-btn is-small rec-btn" disabled={busy} onClick={onToggleRecord} aria-pressed={isRecording}>
          {isRecording ? 'Стоп' : 'Записать'}
        </button>
      </div>
      <div className="take-body">
        <div className="take-state" role="status">
          {isRecording ? 'Идёт запись' : last < 0 ? 'Пока нет записи' : cursor !== null ? 'Просмотр дубля' : 'Последний дубль'}
          <span>{recordedFrames.length} кадр. · {durationSec} с</span>
        </div>
        <div className="take-transport">
          <button className="k-btn is-sign" disabled={isRecording || last < 0}
            title={playing ? 'Пауза' : 'Проиграть дубль на 3D-голове'} onClick={() => setPlaying(v => !v)}>
            {playing ? <Pause size={15}/> : <Play size={15}/>}
          </button>
          <input type="range" min={0} max={Math.max(0,last)} value={isRecording ? Math.max(last, 0) : cursor ?? 0}
            aria-label="Кадр дубля" disabled={last < 1 || isRecording}
            onChange={event => {
              const index = Number(event.target.value);
              setPlaying(false);
              setCursor(index);
              onPreview(recordedFrames[index]);
            }}/>
          <output>{(elapsedMs / 1000).toFixed(2)} с</output>
          {cursor !== null && <button className="k-btn is-sign" title="Вернуться к камере"
            onClick={() => {setPlaying(false); setCursor(null); onPreview(null);}}><X size={15}/></button>}
        </div>
        <details>
          <summary>Экспорт и очистка</summary>
          <div className="k-seg" aria-label="Каналы экспорта">
            {([['both', 'Оба формата'], ['arkit52', '52 ARKit'], ['openxr68', '68 OpenXR']] as const).map(([id,label]) =>
              <button key={id} aria-pressed={exportSchema === id} onClick={() => setExportSchema(id)}>{label}</button>)}
          </div>
          <div className="take-files">
            <button className="k-btn" disabled={last < 0} onClick={downloadJSON}><Download size={15}/> JSON</button>
            <button className="k-btn" disabled={last < 0} onClick={downloadCSV}><Download size={15}/> CSV</button>
            <button className="k-btn" disabled={busy || last < 0 || isRecording} title="Очистить записанные кадры"
              onClick={() => { if (window.confirm('Очистить дубль в памяти?')) onClear(); }}><Trash2 size={15}/> Очистить</button>
          </div>
        </details>
      </div>
    </section>
  );
};


// Save the last completed take, even after the camera stops.
export function TakeFooter({ recordedFrames, isRecording, busy, setBusy, hasFace, replaying }:
  Pick<RecordingDrawerProps, 'recordedFrames' | 'isRecording' | 'busy'> & {
    setBusy: (saving: boolean) => void;
    hasFace: boolean;
    replaying: boolean;
  }) {
  const [saveNote, setSaveNote] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => setSaveNote(null), [recordedFrames]);
  // The take goes into the project as a track of «Лицо из видео»: it plays on a model of the project there
  const saveToProject = async () => {
    setBusy(true);
    setSaveNote(null);
    try {
      const taken = new Set(await projectAssets());
      const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '-');
      let asset = `face-live-${stamp}`;
      for (let i = 2; taken.has(asset); i++) asset = `face-live-${stamp}-${i}`;
      const track = liveTrack(recordedFrames, `live:${asset}`);
      await saveAsset(asset, `${asset}.face.json`, JSON.stringify(track));
      setSaveNote({ ok: true, text: `Дубль сохранён в проект: ${asset}. Он есть в «Лице из видео» → «Сохранённые дорожки».` });
    } catch (err) {
      setSaveNote({ ok: false, text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <footer className="k-panel capture-footer">
      {saveNote ? <span role={saveNote.ok ? 'status' : 'alert'}>{saveNote.text}</span> :
        <span>{isRecording ? 'Идёт запись дубля' : replaying ? 'Просмотр записи на 3D-голове' :
          hasFace ? 'Идёт захват лица' : recordedFrames.length ? 'Дубль готов к сохранению' : 'Ожидание захвата'}</span>}
      <button className="k-btn is-go" disabled={busy || isRecording || !recordedFrames.length || !projectId()}
        title={!projectId() ? 'Откройте живой захват в проекте' : 'Добавить дорожку мимики в «Лицо из видео»'}
        onClick={saveToProject}>
        <FolderInput size={17}/> {busy ? 'Сохранение…' : 'Сохранить дубль в проект'}
      </button>
    </footer>
  );
}
