import {
  Box,
  Download,
  Layers,
  Redo2,
  SlidersHorizontal,
  Sparkles,
  Undo2,
} from 'lucide-react';
import type { StudioStage } from '../types/studio';

interface TopHeaderProps {
  stage: StudioStage;
  onStageChange: (stage: StudioStage) => void;
  canUndo: boolean;
  canRedo: boolean;
  undoLabel?: string;
  onUndo: () => void;
  onRedo: () => void;
  onQuickExportGlb: () => void;
  canExport: boolean;
  isExporting: boolean;
  inspectorOpen: boolean;
  onToggleInspector: () => void;
}

const STAGES: { id: StudioStage; step: string; label: string; icon: typeof Box }[] = [
  { id: 'uv', step: '01', label: 'Модель и UV', icon: Box },
  { id: 'propbr', step: '02', label: 'ProPBRPainter', icon: Sparkles },
  { id: 'layers', step: '03', label: 'Слои и кисть', icon: Layers },
  { id: 'export', step: '04', label: 'Свет и экспорт', icon: SlidersHorizontal },
];

export function TopHeader({
  stage,
  onStageChange,
  canUndo,
  canRedo,
  undoLabel,
  onUndo,
  onRedo,
  onQuickExportGlb,
  canExport,
  isExporting,
  inspectorOpen,
  onToggleInspector,
}: TopHeaderProps) {
  return (
    <header className="forge-header min-h-12 flex-wrap py-1 shrink-0 border-b border-bb-line bg-bb-panel px-3 flex items-center justify-between gap-2 select-none z-30">
      {/* Zone 1: Brand Wordmark */}
      <div className="forge-brand flex items-center gap-2.5 shrink-0">
        <div className="w-7 h-7 rounded bg-bb-link text-[#0F1115] font-bold text-xs flex items-center justify-center tracking-tight">
          PF
        </div>
        <div className="hidden xl:flex items-baseline gap-2">
          <span className="text-[14px] font-semibold tracking-tight text-bb-paper whitespace-nowrap">
            PBR Forge Studio
          </span>
          <span className="hidden xl:inline text-xs font-mono text-bb-muted whitespace-nowrap">
            v4.2
          </span>
        </div>
      </div>

      {/* Zone 2: 4-Stage Pipeline Navigation */}
      <nav aria-label="Этапы работы" className="forge-stages flex min-w-0 max-w-full items-center gap-1 bg-bb-ground p-1 rounded border border-bb-line overflow-x-auto">
        {STAGES.map((item) => {
          const Icon = item.icon;
          const active = stage === item.id;
          return (
            <button
              key={item.id}
              type="button"
              aria-pressed={active}
              data-testid={`stage-tab-${item.id}`}
              onClick={() => onStageChange(item.id)}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                active
                  ? 'bg-bb-field text-bb-paper border border-bb-line'
                  : 'text-bb-muted hover:text-bb-paper border border-transparent'
              }`}
            >
              <span className={`font-mono text-xs ${active ? 'text-bb-link' : 'text-[#616B7D]'}`}>
                {item.step}
              </span>
              <Icon className="w-3.5 h-3.5" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Zone 3: Undo/Redo + Panel Toggle + Primary Export */}
      <div className="forge-actions flex flex-wrap items-center gap-1.5 min-w-0">
        <div className="flex items-center border border-bb-line rounded bg-bb-ground overflow-hidden">
          <button
            type="button"
            data-testid="btn-undo"
            disabled={!canUndo}
            onClick={onUndo}
            title={undoLabel ? `Отменить: ${undoLabel} (Ctrl+Z)` : 'Отменить (Ctrl+Z)'}
            className="h-7 px-2 flex items-center gap-1 text-xs text-bb-paper hover:bg-bb-field disabled:opacity-35 disabled:hover:bg-transparent transition-colors cursor-pointer disabled:cursor-not-allowed"
          >
            <Undo2 className="w-3.5 h-3.5" />
          </button>
          <div className="w-px h-4 bg-bb-field" />
          <button
            type="button"
            data-testid="btn-redo"
            disabled={!canRedo}
            onClick={onRedo}
            title="Повторить (Ctrl+Y)"
            className="h-7 px-2 flex items-center gap-1 text-xs text-bb-paper hover:bg-bb-field disabled:opacity-35 disabled:hover:bg-transparent transition-colors cursor-pointer disabled:cursor-not-allowed"
          >
            <Redo2 className="w-3.5 h-3.5" />
          </button>
        </div>

        <button
          type="button"
          data-testid="btn-toggle-inspector"
          onClick={onToggleInspector}
          title="Скрыть/показать правую панель (H)"
          className={`h-7 px-2.5 rounded text-xs font-medium border whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
            inspectorOpen
              ? 'bg-bb-field border-bb-line text-bb-paper'
              : 'bg-bb-ground border-bb-line text-bb-muted hover:text-bb-paper'
          }`}
        >
          {inspectorOpen ? 'Скрыть' : 'Панель'}
        </button>

        <button
          type="button"
          data-testid="btn-quick-export-glb"
          disabled={!canExport || isExporting}
          onClick={onQuickExportGlb}
          className="h-7 px-3 rounded bg-bb-link hover:bg-bb-hover active:bg-bb-link text-[#0F1115] font-semibold text-xs flex items-center gap-1.5 whitespace-nowrap shrink-0 transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
        >
          <Download className="w-3.5 h-3.5" />
          <span>{isExporting ? 'Экспорт…' : 'Скачать GLB'}</span>
        </button>
      </div>
    </header>
  );
}
