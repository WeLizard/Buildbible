import { Eye, EyeOff, ImagePlus, Trash2 } from 'lucide-react';
import { useRef } from 'react';
import type {
  ReferenceBackdropConfig,
  ReferenceImageItem,
  ReferenceViewSlot,
} from '../types/studio';

interface ReferenceViewsSectionProps {
  references: Partial<Record<ReferenceViewSlot, ReferenceImageItem>>;
  backdrop: ReferenceBackdropConfig;
  onUploadReference: (slot: ReferenceViewSlot, file: File) => void;
  onRemoveReference: (slot: ReferenceViewSlot) => void;
  onBackdropChange: (next: ReferenceBackdropConfig) => void;
}

const SLOTS: { slot: ReferenceViewSlot; label: string; hint: string }[] = [
  { slot: 'front', label: 'Front', hint: 'Спереди' },
  { slot: 'side', label: 'Side', hint: 'Сбоку' },
  { slot: 'back', label: 'Back / 3/4', hint: 'Сзади' },
];

export function ReferenceViewsSection({
  references,
  backdrop,
  onUploadReference,
  onRemoveReference,
  onBackdropChange,
}: ReferenceViewsSectionProps) {
  const inputRefs = useRef<Record<ReferenceViewSlot, HTMLInputElement | null>>({
    front: null,
    side: null,
    back: null,
  });

  const uploadedCount = SLOTS.filter((s) => Boolean(references[s.slot])).length;

  return (
    <section
      data-testid="reference-views-section"
      className="space-y-2.5 pt-3 border-t border-bb-line"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
          Reference Views ({uploadedCount}/3)
        </h2>
        <button
          type="button"
          data-testid="btn-toggle-ref-backdrop"
          disabled={uploadedCount === 0}
          onClick={() =>
            onBackdropChange({ ...backdrop, showInViewport: !backdrop.showInViewport })
          }
          className={`h-6 px-2 rounded text-xs border flex items-center gap-1 cursor-pointer disabled:opacity-35 ${
            backdrop.showInViewport && uploadedCount > 0
              ? 'bg-bb-field border-bb-link/60 text-bb-paper'
              : 'bg-bb-ground border-bb-line text-bb-muted'
          }`}
        >
          {backdrop.showInViewport ? <Eye className="w-3 h-3" /> : <EyeOff className="w-3 h-3" />}
          <span>3D Backdrop</span>
        </button>
      </div>

      <p className="text-xs text-bb-muted">
        Загрузите до 3 ракурсов (PNG/JPG/WebP) — они отображаются на заднем плане сцены, используются локально в ProPBRPainter.
      </p>

      <div className="grid grid-cols-3 gap-1.5">
        {SLOTS.map(({ slot, label, hint }) => {
          const item = references[slot];
          return (
            <div
              key={slot}
              data-testid={`ref-slot-${slot}`}
              className="rounded bg-bb-ground border border-bb-line overflow-hidden flex flex-col"
            >
              <input
                ref={(el) => {
                  inputRefs.current[slot] = el;
                }}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) onUploadReference(slot, file);
                  e.target.value = '';
                }}
              />

              {item ? (
                <div className="relative aspect-square bg-bb-panel group">
                  <img
                    src={item.dataUrl}
                    alt={`${label} reference`}
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute inset-0 bg-black/55 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center gap-1">
                    <button
                      type="button"
                      onClick={() => inputRefs.current[slot]?.click()}
                      title="Заменить ракурс"
                      className="p-1.5 rounded bg-bb-field text-white hover:bg-[#2C354A] cursor-pointer"
                    >
                      <ImagePlus className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      data-testid={`ref-remove-${slot}`}
                      onClick={() => onRemoveReference(slot)}
                      title="Удалить ракурс"
                      className="p-1.5 rounded bg-[#3A1B20] text-[#FF8A8A] hover:bg-[#52242C] cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  data-testid={`ref-upload-btn-${slot}`}
                  onClick={() => inputRefs.current[slot]?.click()}
                  className="aspect-square flex flex-col items-center justify-center gap-1 text-bb-muted hover:text-bb-paper hover:bg-bb-panel transition-colors cursor-pointer p-1.5"
                >
                  <ImagePlus className="w-4 h-4 text-bb-link/80" />
                  <span className="text-xs font-medium">{hint}</span>
                </button>
              )}

              <div className="px-1.5 py-1 border-t border-bb-line flex items-center justify-between text-xs">
                <span className="text-bb-paper font-medium truncate">{label}</span>
                {item && (
                  <span className="font-mono text-bb-muted shrink-0">
                    {item.width}px
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {uploadedCount > 0 && (
        <div className="space-y-2 pt-1">
          {backdrop.showInViewport && (
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Backdrop Opacity</span>
                <span className="font-mono text-bb-paper">
                  {Math.round(backdrop.opacity * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0.15}
                max={1}
                step={0.05}
                value={backdrop.opacity}
                onChange={(e) =>
                  onBackdropChange({ ...backdrop, opacity: parseFloat(e.target.value) })
                }
                className="w-full"
              />
            </div>
          )}

          <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
            <span>Project Refs in ProPBRPainter</span>
            <input
              type="checkbox"
              checked={backdrop.useInProPbr}
              onChange={(e) =>
                onBackdropChange({ ...backdrop, useInProPbr: e.target.checked })
              }
              className="accent-bb-link"
            />
          </label>
        </div>
      )}
    </section>
  );
}
