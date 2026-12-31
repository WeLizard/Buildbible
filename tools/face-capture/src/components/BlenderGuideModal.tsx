import React from 'react';
import { BookOpen, Check, Layers, Radio, ShieldAlert, X, Terminal, Lock } from 'lucide-react';

interface BlenderGuideModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const BlenderGuideModal: React.FC<BlenderGuideModalProps> = ({ isOpen, onClose }) => {
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4 overflow-y-auto">
      <div className="w-full max-w-lg rounded-2xl bg-slate-900 border border-slate-700 p-5 shadow-2xl text-slate-200 animate-in fade-in zoom-in-95 duration-150 my-auto">
        <div className="flex items-center justify-between pb-3 border-b border-slate-800 mb-4">
          <div className="flex items-center gap-2">
            <BookOpen className="w-5 h-5 text-orange-400" />
            <h3 className="font-semibold text-white text-base">
              Инструкция: Подключение к Blender Faceit
            </h3>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-4 text-xs max-h-[70vh] overflow-y-auto pr-1">
          {/* Step 1 */}
          <div className="p-3 bg-slate-950/60 rounded-xl border border-slate-800">
            <div className="flex items-center gap-2 mb-1.5">
              <span className="w-5 h-5 rounded-full bg-orange-500 text-white flex items-center justify-center text-[10px] font-bold">
                1
              </span>
              <span className="font-semibold text-white">
                Подготовка модели в Blender Faceit
              </span>
            </div>
            <p className="text-slate-400 pl-7 leading-relaxed">
              Убедитесь, что для вашего персонажа сгенерированы 52 ARKit шейпкея (Shape Keys) через вкладку Faceit ➔ Shapes ➔ Generate ARKit Expressions.
            </p>
          </div>

          {/* Step 2 */}
          <div className="p-3 bg-slate-950/60 rounded-xl border border-slate-800">
            <div className="flex items-center gap-2 mb-1.5">
              <span className="w-5 h-5 rounded-full bg-orange-500 text-white flex items-center justify-center text-[10px] font-bold">
                2
              </span>
              <span className="font-semibold text-white">
                Открытие вкладки Mocap (Live Recorder)
              </span>
            </div>
            <p className="text-slate-400 pl-7 leading-relaxed">
              В 3D Viewport нажмите клавишу <kbd className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-white font-mono">N</kbd>, чтобы открыть боковую панель. Перейдите во вкладку <strong>Faceit</strong> ➔ раздел <strong>Mocap</strong> (или <strong>Live Recorder</strong>).
            </p>
          </div>

          {/* Step 3 */}
          <div className="p-3 bg-slate-950/60 rounded-xl border border-slate-800">
            <div className="flex items-center gap-2 mb-1.5">
              <span className="w-5 h-5 rounded-full bg-orange-500 text-white flex items-center justify-center text-[10px] font-bold">
                3
              </span>
              <span className="font-semibold text-white">
                Выбор источника Face Cap и порта 9001
              </span>
            </div>
            <div className="pl-7 space-y-1 text-slate-400">
              <p>
                • В выпадающем меню <strong>Source</strong> выберите <strong>Face Cap</strong>.
              </p>
              <p>
                • Убедитесь, что порт указан: <strong className="text-cyan-400 font-mono">9001</strong>.
              </p>
              <p>
                • Нажмите кнопку <strong className="text-emerald-400">Connect</strong> или <strong className="text-emerald-400">Start Recording</strong>.
              </p>
            </div>
          </div>

          {/* Step 4 */}
          <div className="p-3 bg-slate-950/60 rounded-xl border border-slate-800">
            <div className="flex items-center gap-2 mb-1.5">
              <span className="w-5 h-5 rounded-full bg-orange-500 text-white flex items-center justify-center text-[10px] font-bold">
                4
              </span>
              <span className="font-semibold text-white">
                Запуск захвата
              </span>
            </div>
            <p className="text-slate-400 pl-7 leading-relaxed">
              Включите камеру и нажмите <strong>«Включить поток»</strong>. Кадры идут через BuildBible в Blender на этом же компьютере (<code className="text-cyan-400 font-mono">127.0.0.1:9001</code>), персонаж повторяет мимику.
            </p>
          </div>

          {/* Quick Posture Lock Tip */}
          <div className="p-3 bg-cyan-950/40 border border-cyan-500/30 rounded-xl text-cyan-200">
            <div className="flex items-center gap-2 mb-1 text-cyan-300 font-semibold">
              <Lock className="w-4 h-4 text-amber-400" />
              <span>Быстрая смена позы (Фиксация на 5 сек)</span>
            </div>
            <p className="text-[11px] text-slate-300 leading-relaxed pl-6">
              Удерживайте кнопку калибровки <strong>«Центр»</strong> (или нажмите клавишу <kbd className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-white font-mono">L</kbd>), чтобы зафиксировать текущую позу головы и мимику на 5 секунд. Это позволяет поправить осанку или кресло без сбивания калибровки и без дергания персонажа в Blender.
            </p>
          </div>

          {/* Troubleshooting */}
          <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-xl text-amber-200">
            <div className="flex items-center gap-2 mb-1 text-amber-400 font-semibold">
              <ShieldAlert className="w-4 h-4" />
              <span>Частые вопросы и брандмауэр Windows</span>
            </div>
            <ul className="list-disc list-inside space-y-1 text-[11px] text-amber-200/90 pl-1 leading-relaxed">
              <li>
                <strong>Blender и Студия BuildBible — на одном компьютере</strong>: кадры уходят только на 127.0.0.1, другой адрес выбрать нельзя.
              </li>
              <li>
                <strong>Брандмауэр (Windows Firewall)</strong>: если Faceit молчит, разрешите Blender принимать пакеты UDP на порт 9001.
              </li>
              <li>
                <strong>Проверка формата без камеры</strong>: «Тест подключения» в настройках проверяет, что BuildBible отвечает. UDP приём не подтверждает — смотрите на Receiver в Blender.
              </li>
            </ul>
          </div>
        </div>

        <button
          onClick={onClose}
          className="mt-4 w-full py-2 rounded-xl bg-orange-600 hover:bg-orange-500 text-xs font-semibold text-white shadow-lg transition active:scale-95"
        >
          Всё понятно, приступить
        </button>
      </div>
    </div>
  );
};
