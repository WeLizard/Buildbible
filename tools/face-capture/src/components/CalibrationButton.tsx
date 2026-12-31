import React, { useState, useRef, useEffect, useCallback } from 'react';
import { Compass, Lock, Unlock } from 'lucide-react';

interface CalibrationButtonProps {
  onCalibrate: () => void;
  onLockPose: (durationSeconds: number) => void;
  onUnlockPose: () => void;
  isLocked: boolean;
  lockRemainingMs: number;
  variant?: 'compact' | 'standard';
  className?: string;
}

export const CalibrationButton: React.FC<CalibrationButtonProps> = ({
  onCalibrate,
  onLockPose,
  onUnlockPose,
  isLocked,
  lockRemainingMs,
  variant = 'standard',
  className = '',
}) => {
  const [isPressing, setIsPressing] = useState(false);
  const [pressProgress, setPressProgress] = useState(0); // 0 to 1
  const pressStartTimeRef = useRef<number | null>(null);
  const pressTimerAnimRef = useRef<number | null>(null);
  const longPressTriggeredRef = useRef(false);

  const LONG_PRESS_DURATION_MS = 600; // Hold for 600ms to activate 5-second pose lock
  const LOCK_DURATION_SECONDS = 5;

  const cancelPress = useCallback(() => {
    if (pressTimerAnimRef.current) {
      cancelAnimationFrame(pressTimerAnimRef.current);
      pressTimerAnimRef.current = null;
    }
    pressStartTimeRef.current = null;
    setIsPressing(false);
    setPressProgress(0);
  }, []);

  const handlePointerDown = (e: React.PointerEvent) => {
    // Only handle primary button (left mouse button / touch)
    if (e.button !== 0) return;

    if (isLocked) {
      // If already locked, a tap will unlock immediately
      return;
    }

    longPressTriggeredRef.current = false;
    pressStartTimeRef.current = performance.now();
    setIsPressing(true);
    setPressProgress(0);

    const updateProgress = () => {
      if (!pressStartTimeRef.current) return;
      const elapsed = performance.now() - pressStartTimeRef.current;
      const progress = Math.min(1, elapsed / LONG_PRESS_DURATION_MS);
      setPressProgress(progress);

      if (progress >= 1) {
        // Long press threshold reached!
        longPressTriggeredRef.current = true;
        cancelPress();

        // Haptic feedback
        if ('vibrate' in navigator) {
          navigator.vibrate?.([60, 40, 80]);
        }

        onLockPose(LOCK_DURATION_SECONDS);
        return;
      }

      pressTimerAnimRef.current = requestAnimationFrame(updateProgress);
    };

    pressTimerAnimRef.current = requestAnimationFrame(updateProgress);
  };

  const handlePointerUp = () => {
    if (isLocked) {
      // Quick tap while locked unlocks early
      onUnlockPose();
      if ('vibrate' in navigator) {
        navigator.vibrate?.([30]);
      }
      return;
    }

    if (longPressTriggeredRef.current) {
      // Already activated lock on hold, do not fire normal calibrate
      longPressTriggeredRef.current = false;
      cancelPress();
      return;
    }

    // Short click: normal calibration
    cancelPress();
    onCalibrate();
  };

  const handlePointerCancel = () => {
    cancelPress();
    longPressTriggeredRef.current = false;
  };

  useEffect(() => {
    return () => {
      if (pressTimerAnimRef.current) {
        cancelAnimationFrame(pressTimerAnimRef.current);
      }
    };
  }, []);

  // Format remaining seconds
  const remainingSecs = Math.max(0, (lockRemainingMs / 1000)).toFixed(1);
  const lockProgress = Math.max(0, Math.min(1, lockRemainingMs / (LOCK_DURATION_SECONDS * 1000)));

  if (variant === 'compact') {
    return (
      <div className="relative inline-flex items-center select-none">
        <button
          type="button"
          onPointerDown={handlePointerDown}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerCancel}
          onPointerLeave={handlePointerCancel}
          className={`pointer-events-auto relative overflow-hidden flex items-center gap-1.5 px-3 py-1 rounded-full backdrop-blur-md text-[11px] font-semibold shadow-md transition active:scale-95 touch-none ${
            isLocked
              ? 'bg-amber-500/25 hover:bg-amber-500/35 text-amber-300 border border-amber-400/60 shadow-amber-900/40 animate-pulse'
              : 'bg-slate-900/80 hover:bg-slate-800 text-cyan-300 border border-cyan-500/30'
          } ${className}`}
          title={
            isLocked
              ? `Поза зафиксирована (${remainingSecs}с). Нажмите для снятия.`
              : 'Клик: Калибровка центра • Удерживайте: Фиксация позы на 5 сек'
          }
        >
          {/* Progress fill bar during long-press hold */}
          {isPressing && (
            <div
              className="absolute inset-0 bg-amber-400/30 transition-all pointer-events-none"
              style={{ width: `${pressProgress * 100}%` }}
            />
          )}

          {/* Countdown indicator line when locked */}
          {isLocked && (
            <div
              className="absolute bottom-0 left-0 right-0 h-0.5 bg-amber-400 transition-all pointer-events-none"
              style={{ width: `${lockProgress * 100}%` }}
            />
          )}

          {isLocked ? (
            <>
              <Lock className="w-3 h-3 text-amber-400 animate-spin-slow shrink-0" />
              <span className="font-mono text-amber-200">{remainingSecs}с</span>
              <span className="text-[10px] text-amber-400/80 hidden xs:inline">Замок</span>
            </>
          ) : (
            <>
              <Compass
                className={`w-3 h-3 shrink-0 ${
                  isPressing ? 'text-amber-300 scale-110 rotate-45 transition-transform' : 'text-cyan-400'
                }`}
              />
              <span>{isPressing ? 'Держите...' : 'Центр'}</span>
            </>
          )}
        </button>

        {/* Floating tooltip during press */}
        {isPressing && (
          <div className="absolute -top-7 left-1/2 -translate-x-1/2 bg-slate-950/95 text-amber-300 border border-amber-500/50 text-[10px] px-2 py-0.5 rounded-md whitespace-nowrap shadow-xl pointer-events-none animate-bounce z-30">
            Фиксация на 5с: {Math.round(pressProgress * 100)}%
          </div>
        )}
      </div>
    );
  }

  // Standard Variant (used in HeadPoseVisualizer)
  return (
    <div className="relative inline-flex items-center select-none">
      <button
        type="button"
        onPointerDown={handlePointerDown}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerCancel}
        onPointerLeave={handlePointerCancel}
        className={`relative overflow-hidden flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-[11px] font-semibold border transition active:scale-95 touch-none ${
          isLocked
            ? 'bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border-amber-400/50 shadow-md shadow-amber-950/50'
            : 'bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-300 border-cyan-500/40 shadow-sm'
        } ${className}`}
        title={
          isLocked
            ? `Поза зафиксирована на ${remainingSecs}с. Кликните, чтобы разблокировать.`
            : 'Клик: Калибровать нулевую точку • Удержание: Зафиксировать позу на 5 секунд'
        }
      >
        {/* Background hold progress fill */}
        {isPressing && (
          <div
            className="absolute inset-0 bg-amber-400/30 pointer-events-none"
            style={{ width: `${pressProgress * 100}%` }}
          />
        )}

        {/* Remaining countdown bar */}
        {isLocked && (
          <div
            className="absolute bottom-0 left-0 right-0 h-0.5 bg-gradient-to-r from-amber-500 to-yellow-300 pointer-events-none"
            style={{ width: `${lockProgress * 100}%` }}
          />
        )}

        {isLocked ? (
          <>
            <Lock className="w-3.5 h-3.5 text-amber-400 animate-pulse shrink-0" />
            <span className="font-mono font-bold text-amber-200">{remainingSecs}с</span>
            <span className="text-amber-300/90 text-[10px]">Зафиксировано</span>
            <Unlock className="w-3 h-3 text-amber-400/70 hover:text-amber-200 ml-0.5" />
          </>
        ) : (
          <>
            <Compass
              className={`w-3.5 h-3.5 shrink-0 transition-transform ${
                isPressing ? 'text-amber-300 rotate-90 scale-125' : 'text-cyan-400'
              }`}
            />
            <span>{isPressing ? 'Удерживайте...' : 'Центрировать'}</span>
          </>
        )}
      </button>

      {/* Floating tooltip during press */}
      {isPressing && (
        <div className="absolute -top-8 left-1/2 -translate-x-1/2 bg-slate-950/95 text-amber-300 border border-amber-500/50 text-[10px] px-2 py-0.5 rounded-md whitespace-nowrap shadow-xl pointer-events-none animate-bounce z-30">
          Зафиксировать позу на 5с: {Math.round(pressProgress * 100)}%
        </div>
      )}
    </div>
  );
};
