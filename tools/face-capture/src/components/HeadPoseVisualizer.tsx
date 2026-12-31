import React from 'react';
import { RefreshCw, Lock } from 'lucide-react';
import { CalibrationButton } from './CalibrationButton';

interface HeadPoseVisualizerProps {
  rotation: [number, number, number]; // [yaw, pitch, roll] in degrees
  onCalibrate: () => void;
  onReset: () => void;
  isCalibrated: boolean;
  onLockPose?: (durationSeconds: number) => void;
  onUnlockPose?: () => void;
  isLocked?: boolean;
  lockRemainingMs?: number;
}

export const HeadPoseVisualizer: React.FC<HeadPoseVisualizerProps> = ({
  rotation,
  onCalibrate,
  onReset,
  isCalibrated,
  onLockPose = () => {},
  onUnlockPose = () => {},
  isLocked = false,
  lockRemainingMs = 0,
}) => {
  const [yaw, pitch, roll] = rotation;

  return (
    <div className="k-panel capture-pose">
      <div className="k-panel-head">
        <h2>Поворот головы</h2>
        <div>
          {isLocked && (
            <span className="hidden sm:inline-flex items-center gap-1 text-[10px] text-amber-300 font-medium bg-amber-500/20 px-2 py-0.5 rounded-full border border-amber-500/30 animate-pulse">
              <Lock className="w-2.5 h-2.5" />
              Фиксация смещений (5с)
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <CalibrationButton
            onCalibrate={onCalibrate}
            onLockPose={onLockPose}
            onUnlockPose={onUnlockPose}
            isLocked={isLocked}
            lockRemainingMs={lockRemainingMs}
            variant="standard"
          />
          {isCalibrated && !isLocked && (
            <button
              onClick={onReset}
              className="p-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-white transition"
              title="Сбросить калибровку"
            >
              <RefreshCw className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {isLocked && (
        <div className="mb-2 p-1.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 text-[11px] flex items-center justify-between">
          <span className="flex items-center gap-1.5">
            <Lock className="w-3 h-3 text-amber-400 shrink-0" />
            Смещение головы зафиксировано. Поправьте посадку без перекалибровки!
          </span>
          <button
            onClick={onUnlockPose}
            className="text-[10px] underline font-semibold text-amber-300 hover:text-white shrink-0 ml-2"
          >
            Снять
          </button>
        </div>
      )}

      {/* 3D Visualizer Box */}
      <div className="head-angles">
        <div className="w-20 h-20 perspective-[200px] flex items-center justify-center bg-slate-950/60 rounded-xl border border-slate-800/80 shrink-0">
          <svg width="48" height="52" viewBox="0 0 48 52" fill="none" stroke="currentColor"
            strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 29C-3 20 12 16 24 16s27 4 19 13M4 23l1 6 5-2" opacity=".7" />
            <g style={{ transformOrigin: 'center', transform: `rotateY(${-yaw}deg) rotateX(${pitch}deg) rotateZ(${roll}deg)` }}>
              <path d="M9 21C9 10 15 6 24 6s15 4 15 15l-1 10c-1 7-9 13-14 13S11 38 10 31Z" fill="var(--sheet-up)"/>
              <path d="M24 7v36M10 24h28" opacity=".3"/>
              <path d="M15 22h4m10 0h4m-13 11q4 3 8 0" strokeWidth="2.5"/>
              <path d="M24 23l-2 5h4" />
            </g>
            <path d="M7 30c6 7 28 7 34 0" opacity=".6" />
          </svg>
        </div>

        {/* Degrees Grid */}
        <div className="grid grid-cols-3 gap-2 flex-1 text-center">
          <div className="bg-slate-950/70 border border-slate-800/80 rounded-xl p-2">
            <span className="block text-[10px] uppercase font-bold text-slate-400">Поворот Y</span>
            <span className="text-sm font-mono font-semibold text-cyan-400">
              {yaw >= 0 ? `+${yaw.toFixed(1)}` : yaw.toFixed(1)}°
            </span>
          </div>

          <div className="bg-slate-950/70 border border-slate-800/80 rounded-xl p-2">
            <span className="block text-[10px] uppercase font-bold text-slate-400">Кивок X</span>
            <span className="text-sm font-mono font-semibold text-emerald-400">
              {pitch >= 0 ? `+${pitch.toFixed(1)}` : pitch.toFixed(1)}°
            </span>
          </div>

          <div className="bg-slate-950/70 border border-slate-800/80 rounded-xl p-2">
            <span className="block text-[10px] uppercase font-bold text-slate-400">Наклон Z</span>
            <span className="text-sm font-mono font-semibold text-purple-400">
              {roll >= 0 ? `+${roll.toFixed(1)}` : roll.toFixed(1)}°
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
