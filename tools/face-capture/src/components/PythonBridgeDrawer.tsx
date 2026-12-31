import React, { useState } from 'react';
import { Terminal, Copy, Check, Download, X, Play, Code } from 'lucide-react';

interface PythonBridgeDrawerProps {
  isOpen: boolean;
  onClose: () => void;
}

export const PythonBridgeDrawer: React.FC<PythonBridgeDrawerProps> = ({ isOpen, onClose }) => {
  const [copied, setCopied] = useState<string | null>(null);

  if (!isOpen) return null;

  const copyText = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopied(id);
    setTimeout(() => setCopied(null), 2000);
  };


  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4 overflow-y-auto">
      <div className="w-full max-w-lg rounded-2xl bg-slate-900 border border-slate-700 p-5 shadow-2xl text-slate-200 animate-in fade-in zoom-in-95 duration-150 my-auto">
        <div className="flex items-center justify-between pb-3 border-b border-slate-800 mb-4">
          <div className="flex items-center gap-2">
            <Terminal className="w-5 h-5 text-emerald-400" />
            <h3 className="font-semibold text-white text-base">
              Мост BuildBible → Faceit
            </h3>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-4 text-xs">
          <p className="text-slate-300 leading-relaxed">Мост встроен в BuildBible: отдельный сервер или скрипт запускать не нужно. Нажмите «Включить камеру», затем «Включить поток». В Blender: Faceit → Mocap → Live → Face Cap → Receiver, порт 9001.</p>
          <p className="text-slate-400">Кадры уходят в Faceit на том компьютере, где работает Студия BuildBible (127.0.0.1:9001). Запись дубля сохраняется в проект кнопкой «Сохранить дубль в проект» и открывается в «Лице из видео» как дорожка.</p>

          {/* Features */}
          <div className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl space-y-1.5 text-slate-400 text-[11px]">
            <span className="font-semibold text-slate-200 block text-xs">
              Особенности реализации:
            </span>
            <p>• <strong>Формат Face Cap</strong>: сообщения <code className="text-cyan-400">/W &lt;int: index&gt; &lt;float: weight&gt;</code> для всех 52 индексов Faceit.</p>
            <p>• <strong>Вращение головы</strong>: адрес <code className="text-cyan-400">/HR &lt;pitch&gt; &lt;yaw&gt; &lt;roll&gt;</code> в градусах.</p>
            <p>• <strong>68 OpenXR</strong>: по выбору в настройках — <code className="text-cyan-400">/XR/W &lt;int&gt; &lt;float&gt;</code>; Faceit их не читает.</p>
          </div>
        </div>

        <button
          onClick={onClose}
          className="mt-5 w-full py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-white transition"
        >
          Закрыть
        </button>
      </div>
    </div>
  );
};
