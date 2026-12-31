import React, { useRef, useEffect, useState, useCallback, useMemo } from 'react';
import {
  Camera, CameraOff,
  SwitchCamera,
  Maximize2,
  Minimize2,
  Eye,
  EyeOff,
  Sun,
  SunMoon,
  SunDim,
  AlertCircle,
  AlertTriangle,
  FlipHorizontal,
  Lock,
  Grid3X3,
  Layers,
  Sparkles,
  Sliders,
  Crosshair,
  Compass,
  CheckCircle2,
  X,
  Palette,
  Scan,
} from 'lucide-react';
import { FaceLandmarker, type NormalizedLandmark } from '@mediapipe/tasks-vision';
import { CalibrationButton } from './CalibrationButton';
import { useLightingAnalysis } from '../hooks/useLightingAnalysis';
import type { TrackingEngineMode } from '../services/faceTracker';
import type { Tongue5DofMetrics } from '../services/openxrShapes';
import { GLR_TONGUE_INDICES } from '../services/glrEngine';
import { tonguePreviewPoint, type TongueObservation } from '../services/tongueEvidence';
import { FACE_OVAL_RING, type OpticalMapsFrame } from '../services/opticalMapsEngine';
import { OPTICAL_OVERLAY_LABELS, type CameraOverlayMapOption } from './OpticalMapsPanel';

export type MeshMode = 'full' | 'cyber' | 'contours' | 'points';
export type MeshColorTheme = 'cyan' | 'emerald' | 'purple' | 'amber' | 'white';

interface MocapCameraProps {
  onRequestStart: () => Promise<boolean>;
  onStopped: () => void;
  onFrame: (video: HTMLVideoElement, timestamp: number) => void;
  landmarks?: NormalizedLandmark[];
  hasFace: boolean;
  isStreaming: boolean;
  mirror: boolean;
  onToggleMirror: () => void;
  onCalibrate: () => void;
  rotation: [number, number, number];
  onLockPose?: (durationSeconds: number) => void;
  onUnlockPose?: () => void;
  isLocked?: boolean;
  lockRemainingMs?: number;
  isTongueOut?: boolean;
  tongueScore?: number;
  tongueObservation?: TongueObservation;
  opticalMaps?: OpticalMapsFrame;
  opticalOverlayMap?: CameraOverlayMapOption;
  onClearOpticalOverlay?: () => void;
  glrLandmarks729?: Float32Array;
  glrConfidences729?: Float32Array;
  engine?: TrackingEngineMode;
  glrInferenceMs?: number;
  tongueMetrics?: Tongue5DofMetrics;
}

export type GlrOverlayLayer = 'all729' | 'tongue66' | 'confidence';
const GLR_TONGUE_SET = new Set(GLR_TONGUE_INDICES);

// Color palette themes for the 3D Face Mesh
const COLOR_THEMES: Record<
  MeshColorTheme,
  {
    name: string;
    primary: string; // Base stroke
    glow: string; // Highlights and nodes
    accent: string; // Secondary details
    rgb: string; // Raw rgb for rgba()
    dotColor: string;
  }
> = {
  cyan: {
    name: 'Кибер-циан',
    primary: '#06b6d4',
    glow: '#22d3ee',
    accent: '#38bdf8',
    rgb: '6, 182, 212',
    dotColor: '#67e8f9',
  },
  emerald: {
    name: 'Матричный зеленый',
    primary: '#10b981',
    glow: '#34d399',
    accent: '#6ee7b7',
    rgb: '16, 185, 129',
    dotColor: '#a7f3d0',
  },
  purple: {
    name: 'Неоновый фиолетовый',
    primary: '#a855f7',
    glow: '#c084fc',
    accent: '#e879f9',
    rgb: '168, 85, 247',
    dotColor: '#f0abfc',
  },
  amber: {
    name: 'Янтарный / Золото',
    primary: '#f59e0b',
    glow: '#fbbf24',
    accent: '#fde047',
    rgb: '245, 158, 11',
    dotColor: '#fef08a',
  },
  white: {
    name: 'Контрастный белый',
    primary: '#e2e8f0',
    glow: '#ffffff',
    accent: '#94a3b8',
    rgb: '226, 232, 240',
    dotColor: '#ffffff',
  },
};

// Crucial anatomical anchor landmarks for expression & face fitting control
const KEY_ANCHOR_LANDMARKS = [
  { idx: 4, label: 'Нос' },
  { idx: 168, label: 'Переносица' },
  { idx: 152, label: 'Подбородок' },
  { idx: 61, label: 'Губы П' },
  { idx: 291, label: 'Губы Л' },
  { idx: 0, label: 'Верхн. губа' },
  { idx: 17, label: 'Нижн. губа' },
  { idx: 33, label: 'Глаз П' },
  { idx: 133, label: 'Глаз П внутр' },
  { idx: 263, label: 'Глаз Л' },
  { idx: 362, label: 'Глаз Л внутр' },
  { idx: 70, label: 'Бровь П' },
  { idx: 300, label: 'Бровь Л' },
  { idx: 234, label: 'Скула П' },
  { idx: 454, label: 'Скула Л' },
];

export const MocapCamera: React.FC<MocapCameraProps> = ({
  onRequestStart,
  onStopped,
  onFrame,
  landmarks,
  hasFace,
  isStreaming,
  mirror,
  onToggleMirror,
  onCalibrate,
  rotation,
  onLockPose = () => {},
  onUnlockPose = () => {},
  isLocked = false,
  lockRemainingMs = 0,
  isTongueOut = false,
  tongueScore = 0,
  tongueObservation,
  opticalMaps,
  opticalOverlayMap = 'off',
  onClearOpticalOverlay,
  glrLandmarks729,
  glrConfidences729,
  engine = 'mediapipe',
  glrInferenceMs,
  tongueMetrics,
}) => {
  const [glrOverlayLayer, setGlrOverlayLayer] = useState<GlrOverlayLayer>('all729');
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const opticalCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const [facingMode, setFacingMode] = useState<'user' | 'environment'>('user');
  const [showMesh, setShowMesh] = useState<boolean>(() => {
    return localStorage.getItem('faceit_show_mesh') !== 'false';
  });
  const [meshMode, setMeshMode] = useState<MeshMode>(() => {
    return (localStorage.getItem('faceit_mesh_mode') as MeshMode) || 'full';
  });
  const [colorTheme, setColorTheme] = useState<MeshColorTheme>(() => {
    return (localStorage.getItem('faceit_mesh_theme') as MeshColorTheme) || 'cyan';
  });
  const [meshOpacity, setMeshOpacity] = useState<number>(() => {
    const saved = localStorage.getItem('faceit_mesh_opacity');
    return saved ? parseFloat(saved) : 0.75;
  });
  const [showAllPoints, setShowAllPoints] = useState<boolean>(() => {
    return localStorage.getItem('faceit_mesh_points') === 'true';
  });
  const [showAnchors, setShowAnchors] = useState<boolean>(true);
  const [showGizmo, setShowGizmo] = useState<boolean>(true);
  const [showFitHUD, setShowFitHUD] = useState<boolean>(true);
  const [showSettingsDrawer, setShowSettingsDrawer] = useState<boolean>(false);

  const [cameraError, setCameraError] = useState<string | null>(null);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [wakeLockActive, setWakeLockActive] = useState<boolean>(false);
  const [showLightDetails, setShowLightDetails] = useState<boolean>(false);
  const wakeLockRef = useRef<WakeLockSentinel | null>(null);
  const activeRequestIdRef = useRef<number>(0);
  const activeStreamRef = useRef<MediaStream | null>(null);
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraStarting, setCameraStarting] = useState(false);

  // Real-time camera feed lighting analyzer for accurate face tracking
  const lighting = useLightingAnalysis(videoRef, landmarks, hasFace);

  // Persist preferences
  useEffect(() => {
    localStorage.setItem('faceit_show_mesh', String(showMesh));
    localStorage.setItem('faceit_mesh_mode', meshMode);
    localStorage.setItem('faceit_mesh_theme', colorTheme);
    localStorage.setItem('faceit_mesh_opacity', String(meshOpacity));
    localStorage.setItem('faceit_mesh_points', String(showAllPoints));
  }, [showMesh, meshMode, colorTheme, meshOpacity, showAllPoints]);

  // Initialize Camera stream with request cancellation token & safe play handling
  const startCamera = useCallback(async () => {
    const requestId = ++activeRequestIdRef.current;
    setCameraError(null);
    setCameraStarting(true);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCameraError('Камера недоступна: нужен HTTPS или localhost и разрешение браузера.');
      setCameraStarting(false);
      return;
    }

    try {
      if (!await onRequestStart() || requestId !== activeRequestIdRef.current) return;
      // Safely stop previous stream tracks before starting a new one
      if (activeStreamRef.current) {
        activeStreamRef.current.getTracks().forEach((track) => track.stop());
        activeStreamRef.current = null;
      }
      if (videoRef.current && videoRef.current.srcObject) {
        const currentStream = videoRef.current.srcObject as MediaStream;
        currentStream.getTracks().forEach((track) => track.stop());
        videoRef.current.srcObject = null;
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: facingMode },
          width: { ideal: 640 },
          height: { ideal: 480 },
          frameRate: { ideal: 60, min: 30 },
        },
      });

      // If a newer request was initiated while awaiting getUserMedia, abort immediately
      if (requestId !== activeRequestIdRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      activeStreamRef.current = stream;
      setCameraActive(true);

      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        try {
          await videoRef.current.play();
        } catch (playErr: unknown) {
          // Playback interruption by another load request or browser gesture constraint is non-fatal
          if (
            (playErr instanceof DOMException && playErr.name === 'AbortError') ||
            (playErr instanceof Error &&
              playErr.message.includes('interrupted by a new load request'))
          ) {
            return;
          }
          if (
            playErr instanceof DOMException &&
            playErr.name === 'NotAllowedError'
          ) {
            console.warn('Autoplay awaiting user interaction:', playErr);
            return;
          }
          console.warn('Camera play() notice:', playErr);
        }
      }
    } catch (err: unknown) {
      if (requestId !== activeRequestIdRef.current) {
        return;
      }
      if (
        (err instanceof DOMException && err.name === 'AbortError') ||
        (err instanceof Error &&
          err.message.includes('interrupted by a new load request'))
      ) {
        return;
      }

      console.error('Camera access error:', err);
      let errorMsg =
        'Не удалось получить доступ к камере. Разрешите доступ в настройках браузера.';
      if (err instanceof DOMException) {
        if (
          err.name === 'NotAllowedError' ||
          err.name === 'PermissionDeniedError'
        ) {
          errorMsg =
            'Доступ к камере отклонен. Разрешите доступ в настройках браузера.';
        } else if (
          err.name === 'NotFoundError' ||
          err.name === 'DevicesNotFoundError'
        ) {
          errorMsg = 'Камера не найдена на этом устройстве.';
        } else if (
          err.name === 'NotReadableError' ||
          err.name === 'TrackStartError'
        ) {
          errorMsg = 'Камера занята другим приложением или системой.';
        }
      }
      setCameraError(errorMsg);
    } finally {if (requestId === activeRequestIdRef.current) setCameraStarting(false);}
  }, [facingMode, onRequestStart]);

  const stopCamera = useCallback(() => {
    activeRequestIdRef.current++;setCameraActive(false);setCameraStarting(false);
    activeStreamRef.current?.getTracks().forEach(track => track.stop());activeStreamRef.current=null;
    if(videoRef.current){videoRef.current.pause();videoRef.current.srcObject=null;}
    void wakeLockRef.current?.release();wakeLockRef.current=null;setWakeLockActive(false);
    onStopped();
  }, [onStopped]);
  useEffect(() => {
    const hidden = () => {if(document.hidden) stopCamera();};
    const message = (event: MessageEvent) => {if(event.origin === location.origin && event.source === window.parent && event.data?.type === 'mocap-pause') stopCamera();};
    document.addEventListener('visibilitychange',hidden);window.addEventListener('message',message);window.addEventListener('pagehide',stopCamera);
    return () => {document.removeEventListener('visibilitychange',hidden);window.removeEventListener('message',message);window.removeEventListener('pagehide',stopCamera);stopCamera();};
  }, [stopCamera]);

  // Request WakeLock to prevent screen dimming while tracking
  const toggleWakeLock = async () => {
    if ('wakeLock' in navigator) {
      try {
        if (!wakeLockActive) {
          wakeLockRef.current = await navigator.wakeLock.request('screen');
          setWakeLockActive(true);
        } else {
          await wakeLockRef.current?.release();
          wakeLockRef.current = null;
          setWakeLockActive(false);
        }
      } catch (err) {
        console.warn('WakeLock error:', err);
      }
    }
  };

  // Fullscreen toggle
  const toggleFullscreen = () => {
    if (!document.fullscreenElement && containerRef.current) {
      containerRef.current.requestFullscreen().catch(() => {});
      setIsFullscreen(true);
    } else {
      document.exitFullscreen().catch(() => {});
      setIsFullscreen(false);
    }
  };

  // Frame processing loop using requestAnimationFrame
  useEffect(() => {
    if (!cameraActive) return;
    let animId: number;

    const renderLoop = () => {
      if (
        activeStreamRef.current &&
        !document.hidden &&
        videoRef.current &&
        videoRef.current.readyState >= 2 &&
        !videoRef.current.paused
      ) {
        const now = performance.now();
        onFrame(videoRef.current, now);
      }
      animId = requestAnimationFrame(renderLoop);
    };

    animId = requestAnimationFrame(renderLoop);
    return () => cancelAnimationFrame(animId);
  }, [onFrame, cameraActive]);

  // Face fitting quality & bounding diagnostics
  const fitDiagnostics = useMemo(() => {
    if (!landmarks || landmarks.length === 0 || !hasFace) {
      return {
        hasFace: false,
        statusText: 'Поиск лица...',
        statusColor: 'text-amber-400',
        qualityScore: 0,
        distanceText: 'Лицо вне кадра',
        box: null,
      };
    }

    let minX = 1,
      maxX = 0,
      minY = 1,
      maxY = 0;
    for (let i = 0; i < landmarks.length; i++) {
      const lm = landmarks[i];
      if (lm.x < minX) minX = lm.x;
      if (lm.x > maxX) maxX = lm.x;
      if (lm.y < minY) minY = lm.y;
      if (lm.y > maxY) maxY = lm.y;
    }

    const faceW = maxX - minX;
    const centerX = (minX + maxX) / 2;
    const [yaw, pitch, roll] = rotation;

    let distanceText = 'Оптимальная дистанция';
    let statusColor = 'text-emerald-400';
    let qualityScore = 95;

    if (faceW < 0.22) {
      distanceText = 'Приблизьтесь к камере';
      statusColor = 'text-amber-400';
      qualityScore = 70;
    } else if (faceW > 0.68) {
      distanceText = 'Слишком близко к камере';
      statusColor = 'text-amber-400';
      qualityScore = 75;
    }

    if (centerX < 0.32 || centerX > 0.68) {
      qualityScore = Math.max(50, qualityScore - 15);
      if (statusColor === 'text-emerald-400') statusColor = 'text-amber-300';
    }

    if (Math.abs(yaw) > 35 || Math.abs(pitch) > 30 || Math.abs(roll) > 30) {
      qualityScore = Math.max(45, qualityScore - 20);
      statusColor = 'text-amber-400';
    }

    return {
      hasFace: true,
      statusText:
        qualityScore >= 85
          ? 'Отличное попадание точек'
          : qualityScore >= 65
          ? 'Хороший захват'
          : 'Выровняйте положение лица',
      statusColor,
      qualityScore,
      distanceText,
      box: { minX, maxX, minY, maxY, faceW },
    };
  }, [landmarks, hasFace, rotation]);

  // Main Canvas 3D Face Mesh Drawing Pipeline
  useEffect(() => {
    const canvas = canvasRef.current;
    const video = videoRef.current;
    if (!canvas || !video) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
      if (video.videoWidth > 0 && video.videoHeight > 0) {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
      }
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (!cameraActive || !landmarks?.length || !hasFace) {
      return;
    }

    const w = canvas.width;
    const h = canvas.height;
    if (opticalMaps && opticalOverlayMap !== 'off') {
      const { roi, width, height } = opticalMaps;
      const scratch = opticalCanvasRef.current ??= document.createElement('canvas');
      if (scratch.width !== width || scratch.height !== height) {
        scratch.width = width;
        scratch.height = height;
      }
      const map = new ImageData(new Uint8ClampedArray(opticalMaps[`${opticalOverlayMap}Rgba`]), width, height);
      scratch.getContext('2d')?.putImageData(map, 0, 0);
      ctx.save();
      ctx.globalAlpha = 0.56;
      if (mirror) {
        ctx.translate(w, 0);
        ctx.scale(-1, 1);
      }
      ctx.beginPath();
      for (const [i, id] of FACE_OVAL_RING.entries()) {
        const { x, y } = landmarks[id];
        if (i === 0) ctx.moveTo(x * w, y * h);
        else ctx.lineTo(x * w, y * h);
      }
      ctx.closePath();
      ctx.clip();
      ctx.drawImage(scratch, roi.x * w, roi.y * h, roi.w * w, roi.h * h);
      ctx.restore();
    }

    if (!showMesh) return;
    const theme = COLOR_THEMES[colorTheme];
    const baseOpacity = meshOpacity;

    // Helper: Normalized to Canvas Pixel Coordinates (with mirror handling)
    const pt = (idx: number) => {
      const lm = landmarks[idx];
      if (!lm) return { x: 0, y: 0, z: 0 };
      const x = mirror ? (1.0 - lm.x) * w : lm.x * w;
      const y = lm.y * h;
      const z = lm.z ?? 0;
      return { x, y, z };
    };

    // Calculate z-bounds for authentic 3D spatial depth shading
    let minZ = 1;
    let maxZ = -1;
    for (let i = 0; i < landmarks.length; i++) {
      const z = landmarks[i].z ?? 0;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    const zRange = Math.max(0.001, maxZ - minZ);

    // -------------------------------------------------------------
    // 1. CYBER MASK MODE: Semi-transparent Holographic Polygon Fill
    // -------------------------------------------------------------
    if (meshMode === 'cyber') {
      // Key facial zones for subtle polygonal shading
      const foreheadTriangles = [
        [10, 338, 297],
        [10, 109, 67],
        [10, 151, 9],
        [9, 8, 168],
        [168, 6, 197],
        [297, 332, 284],
        [67, 103, 54],
      ];

      const cheekTriangles = [
        [117, 118, 101],
        [346, 347, 330],
        [50, 101, 205],
        [280, 330, 425],
        [123, 147, 213],
        [352, 376, 433],
      ];

      const chinTriangles = [
        [152, 148, 176],
        [152, 377, 400],
        [152, 176, 149],
        [152, 400, 378],
        [17, 18, 200],
        [200, 199, 175],
      ];

      const fillPolygon = (indices: number[], alpha: number) => {
        ctx.beginPath();
        for (let i = 0; i < indices.length; i++) {
          const p = pt(indices[i]);
          if (i === 0) ctx.moveTo(p.x, p.y);
          else ctx.lineTo(p.x, p.y);
        }
        ctx.closePath();
        ctx.fillStyle = `rgba(${theme.rgb}, ${alpha * baseOpacity})`;
        ctx.fill();
      };

      foreheadTriangles.forEach((tri) => fillPolygon(tri, 0.08));
      cheekTriangles.forEach((tri) => fillPolygon(tri, 0.06));
      chinTriangles.forEach((tri) => fillPolygon(tri, 0.07));
    }

    // -------------------------------------------------------------
    // 2. FULL 3D TESSELLATION WIREFRAME (2,556 Triangles Connections)
    // -------------------------------------------------------------
    if (meshMode === 'full' || meshMode === 'cyber') {
      const tessellation = FaceLandmarker.FACE_LANDMARKS_TESSELATION;

      // Group connections into 2 depth tiers for crisp 3D depth perception
      // Tier 1 (foreground/midground): brighter, sharper
      // Tier 2 (lateral/background temples & perimeter): slightly softer
      ctx.beginPath();
      ctx.lineWidth = meshMode === 'cyber' ? 1.0 : 0.8;
      ctx.strokeStyle = `rgba(${theme.rgb}, ${
        meshMode === 'cyber' ? baseOpacity * 0.45 : baseOpacity * 0.4
      })`;

      for (let i = 0; i < tessellation.length; i++) {
        const conn = tessellation[i];
        const p1 = pt(conn.start);
        const p2 = pt(conn.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();
    }

    // -------------------------------------------------------------
    // 3. ANATOMICAL CONTOURS & FEATURE HIGHLIGHTS
    // -------------------------------------------------------------
    if (meshMode === 'full' || meshMode === 'cyber' || meshMode === 'contours') {
      const contours = FaceLandmarker.FACE_LANDMARKS_CONTOURS;
      ctx.beginPath();
      ctx.lineWidth = meshMode === 'contours' ? 2.0 : 1.6;
      ctx.strokeStyle = `rgba(${theme.rgb}, ${Math.min(1.0, baseOpacity * 0.95)})`;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';

      for (let i = 0; i < contours.length; i++) {
        const conn = contours[i];
        const p1 = pt(conn.start);
        const p2 = pt(conn.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();

      // Additional distinct colors for critical expression zones
      // Lips (accent pink / warm highlight for phonemes & speech validation)
      const lips = FaceLandmarker.FACE_LANDMARKS_LIPS;
      ctx.beginPath();
      ctx.lineWidth = 2.0;
      ctx.strokeStyle =
        colorTheme === 'amber'
          ? 'rgba(251, 146, 60, 0.9)'
          : colorTheme === 'purple'
          ? 'rgba(244, 114, 182, 0.9)'
          : 'rgba(236, 72, 153, 0.85)';
      for (let i = 0; i < lips.length; i++) {
        const conn = lips[i];
        const p1 = pt(conn.start);
        const p2 = pt(conn.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();

      // Eyebrows
      const leftBrow = FaceLandmarker.FACE_LANDMARKS_LEFT_EYEBROW;
      const rightBrow = FaceLandmarker.FACE_LANDMARKS_RIGHT_EYEBROW;
      ctx.beginPath();
      ctx.lineWidth = 2.2;
      ctx.strokeStyle = theme.glow;
      for (let i = 0; i < leftBrow.length; i++) {
        const c = leftBrow[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      for (let i = 0; i < rightBrow.length; i++) {
        const c = rightBrow[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();

      // Eyes outer contour glow
      const leftEye = FaceLandmarker.FACE_LANDMARKS_LEFT_EYE;
      const rightEye = FaceLandmarker.FACE_LANDMARKS_RIGHT_EYE;
      ctx.beginPath();
      ctx.lineWidth = 1.8;
      ctx.strokeStyle = theme.accent;
      for (let i = 0; i < leftEye.length; i++) {
        const c = leftEye[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      for (let i = 0; i < rightEye.length; i++) {
        const c = rightEye[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();
    }

    // -------------------------------------------------------------
    // 4. IRIS & GAZE TRACKING RETICLES (Landmarks 468-477)
    // -------------------------------------------------------------
    if (landmarks.length >= 478) {
      const leftIrisCenter = pt(473);
      const rightIrisCenter = pt(468);

      const drawIrisReticle = (center: { x: number; y: number }, label: string) => {
        // Outer concentric ring
        ctx.strokeStyle = theme.glow;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(center.x, center.y, 6, 0, Math.PI * 2);
        ctx.stroke();

        // Inner pupil center point
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(center.x, center.y, 2.5, 0, Math.PI * 2);
        ctx.fill();

        // Mini targeting crosshairs
        ctx.strokeStyle = `rgba(${theme.rgb}, 0.8)`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(center.x - 9, center.y);
        ctx.lineTo(center.x + 9, center.y);
        ctx.moveTo(center.x, center.y - 9);
        ctx.lineTo(center.x, center.y + 9);
        ctx.stroke();
      };

      drawIrisReticle(leftIrisCenter, 'L');
      drawIrisReticle(rightIrisCenter, 'R');

      // Connect Iris boundary points
      const leftIrisEdges = FaceLandmarker.FACE_LANDMARKS_LEFT_IRIS;
      const rightIrisEdges = FaceLandmarker.FACE_LANDMARKS_RIGHT_IRIS;
      ctx.beginPath();
      ctx.lineWidth = 1.2;
      ctx.strokeStyle = theme.glow;
      for (let i = 0; i < leftIrisEdges.length; i++) {
        const c = leftIrisEdges[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      for (let i = 0; i < rightIrisEdges.length; i++) {
        const c = rightIrisEdges[i];
        const p1 = pt(c.start);
        const p2 = pt(c.end);
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
      }
      ctx.stroke();
    }

    // -------------------------------------------------------------
    // 5. ALL 478 LANDMARK VERTEX DOTS (Density Inspection)
    // -------------------------------------------------------------
    if (showAllPoints || meshMode === 'points') {
      ctx.fillStyle = theme.dotColor;
      for (let i = 0; i < landmarks.length; i++) {
        const p = pt(i);
        const depthNorm = 1.0 - (p.z - minZ) / zRange; // 1 = near/bright, 0 = far
        const r = meshMode === 'points' ? 1.8 : 1.2;

        ctx.globalAlpha = Math.max(0.25, depthNorm * baseOpacity);
        ctx.beginPath();
        ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1.0;
    }

    // -------------------------------------------------------------
    // 6. KEY ANCHOR REPER POINTS (Crucial for expression accuracy)
    // -------------------------------------------------------------
    if (showAnchors || meshMode === 'points') {
      KEY_ANCHOR_LANDMARKS.forEach((anchor) => {
        const p = pt(anchor.idx);
        if (!p) return;

        // Outer glowing halo ring
        ctx.beginPath();
        ctx.arc(p.x, p.y, 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = theme.glow;
        ctx.lineWidth = 1.5;
        ctx.stroke();

        // Core solid anchor center
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
      });
    }

    // -------------------------------------------------------------
    // 7. 3D HEAD ORIENTATION POSE GIZMO (Yaw, Pitch, Roll Triad)
    // -------------------------------------------------------------
    if (showGizmo) {
      const noseTip = pt(4);
      const [yaw, pitch, roll] = rotation;
      const gizmoLen = Math.min(w, h) * 0.11;

      // Adjust angles for mirrored video view
      const effectiveYaw = mirror ? -yaw : yaw;
      const effectiveRoll = mirror ? -roll : roll;

      const radYaw = (effectiveYaw * Math.PI) / 180;
      const radPitch = (pitch * Math.PI) / 180;
      const radRoll = (effectiveRoll * Math.PI) / 180;

      // X Axis (Pitch - Red Arrow)
      const xEnd = {
        x: noseTip.x + Math.cos(radRoll) * gizmoLen,
        y: noseTip.y + Math.sin(radRoll) * gizmoLen,
      };
      ctx.strokeStyle = '#ef4444';
      ctx.lineWidth = 3.5;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(noseTip.x, noseTip.y);
      ctx.lineTo(xEnd.x, xEnd.y);
      ctx.stroke();

      // Y Axis (Yaw - Green Arrow)
      const yEnd = {
        x: noseTip.x - Math.sin(radRoll) * gizmoLen,
        y: noseTip.y + Math.cos(radRoll) * gizmoLen,
      };
      ctx.strokeStyle = '#22c55e';
      ctx.beginPath();
      ctx.moveTo(noseTip.x, noseTip.y);
      ctx.lineTo(yEnd.x, yEnd.y);
      ctx.stroke();

      // Z Axis (Forward vector pointing towards camera - Blue Arrow)
      const zEnd = {
        x: noseTip.x + Math.sin(radYaw) * (gizmoLen * 0.85),
        y: noseTip.y - Math.sin(radPitch) * (gizmoLen * 0.85),
      };
      ctx.strokeStyle = '#38bdf8';
      ctx.beginPath();
      ctx.moveTo(noseTip.x, noseTip.y);
      ctx.lineTo(zEnd.x, zEnd.y);
      ctx.stroke();

      // Center pivot point
      ctx.fillStyle = '#ffffff';
      ctx.beginPath();
      ctx.arc(noseTip.x, noseTip.y, 4, 0, Math.PI * 2);
      ctx.fill();
    }

    // -------------------------------------------------------------
    // 7.4. GOOGLE GLR v4: 729 POINTS (663 FACE + 66 TONGUE) WITH PER-POINT CONFIDENCE
    // -------------------------------------------------------------
    if (engine === 'glr-v4' && glrLandmarks729 && glrConfidences729 && glrLandmarks729.length >= 1458) {
      let tsx = 0, tsy = 0, tsw = 0;
      ctx.save();
      for (let i = 0; i < 729; i++) {
        const tongue = GLR_TONGUE_SET.has(i);
        if (!tongue && glrOverlayLayer === 'tongue66') continue;
        const conf = glrConfidences729[i];
        const px = (mirror ? 1.0 - glrLandmarks729[i * 2] : glrLandmarks729[i * 2]) * w;
        const py = glrLandmarks729[i * 2 + 1] * h;
        if (tongue) {
          const wgt = Math.max(0.05, conf);
          tsx += px * wgt; tsy += py * wgt; tsw += wgt;
          ctx.fillStyle = conf > 0.65 ? `rgba(251, 113, 133, ${0.95 * baseOpacity})`
            : conf > 0.35 ? `rgba(244, 114, 182, ${0.75 * baseOpacity})` : `rgba(251, 191, 36, ${0.4 * baseOpacity})`;
        } else if (glrOverlayLayer === 'confidence') {
          ctx.fillStyle = conf > 0.7 ? `rgba(52, 211, 153, ${0.85 * baseOpacity})`
            : conf > 0.4 ? `rgba(251, 191, 36, ${0.75 * baseOpacity})` : `rgba(244, 63, 94, ${0.55 * baseOpacity})`;
        } else {
          ctx.fillStyle = `rgba(52, 211, 153, ${Math.max(0.25, conf) * baseOpacity * 0.78})`;
        }
        ctx.beginPath();
        ctx.arc(px, py, tongue ? (conf > 0.5 ? 2.2 : 1.5) : glrOverlayLayer === 'confidence' ? 1.7 : 1.25, 0, Math.PI * 2);
        ctx.fill();
      }
      if (tsw > 0 && ((tongueMetrics?.confidence ?? 0) > 0.3 || isTongueOut)) {
        ctx.strokeStyle = '#fb7185'; ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.arc(tsx / tsw, tsy / tsw, 6, 0, Math.PI * 2); ctx.stroke();
      }
      ctx.restore();
    }

    // -------------------------------------------------------------
    // 7.5. CURRENT MEASURED 2D TONGUE PATCH (not depth or output strength)
    // -------------------------------------------------------------
    const tonguePoint = tonguePreviewPoint(tongueObservation, mirror);
    if (tonguePoint) {
      const x = tonguePoint.x * w, y = tonguePoint.y * h;
      ctx.save();
      ctx.strokeStyle = '#fb7185';
      ctx.fillStyle = '#ffffff';
      ctx.lineWidth = 2;
      ctx.beginPath();ctx.arc(x, y, 5, 0, Math.PI * 2);ctx.stroke();
      ctx.beginPath();ctx.arc(x, y, 2, 0, Math.PI * 2);ctx.fill();
      ctx.font = '11px sans-serif';ctx.fillText('язык · 2D', x + 8, y - 6);
      ctx.restore();
    }

    // -------------------------------------------------------------
    // 8. CYBER CORNER BRACKETS AROUND FACE BOUNDING BOX
    // -------------------------------------------------------------
    if (showFitHUD && fitDiagnostics.box) {
      const b = fitDiagnostics.box;
      const pad = 0.04;
      const minXNorm = mirror ? 1.0 - b.maxX - pad : b.minX - pad;
      const maxXNorm = mirror ? 1.0 - b.minX + pad : b.maxX + pad;
      const minYNorm = Math.max(0, b.minY - pad);
      const maxYNorm = Math.min(1, b.maxY + pad);

      const bx = minXNorm * w;
      const by = minYNorm * h;
      const bw = (maxXNorm - minXNorm) * w;
      const bh = (maxYNorm - minYNorm) * h;
      const cornerLen = Math.min(bw, bh) * 0.18;

      ctx.strokeStyle = `rgba(${theme.rgb}, 0.5)`;
      ctx.lineWidth = 1.8;

      // Top-Left corner
      ctx.beginPath();
      ctx.moveTo(bx, by + cornerLen);
      ctx.lineTo(bx, by);
      ctx.lineTo(bx + cornerLen, by);
      ctx.stroke();

      // Top-Right corner
      ctx.beginPath();
      ctx.moveTo(bx + bw - cornerLen, by);
      ctx.lineTo(bx + bw, by);
      ctx.lineTo(bx + bw, by + cornerLen);
      ctx.stroke();

      // Bottom-Left corner
      ctx.beginPath();
      ctx.moveTo(bx, by + bh - cornerLen);
      ctx.lineTo(bx, by + bh);
      ctx.lineTo(bx + cornerLen, by + bh);
      ctx.stroke();

      // Bottom-Right corner
      ctx.beginPath();
      ctx.moveTo(bx + bw - cornerLen, by + bh);
      ctx.lineTo(bx + bw, by + bh);
      ctx.lineTo(bx + bw, by + bh - cornerLen);
      ctx.stroke();
    }
  }, [
    landmarks,
    showMesh,
    meshMode,
    colorTheme,
    meshOpacity,
    showAllPoints,
    showAnchors,
    showGizmo,
    showFitHUD,
    hasFace,
    mirror,
    rotation,
    fitDiagnostics,
    tongueObservation,
    opticalMaps,
    opticalOverlayMap,
    cameraActive,
    glrLandmarks729,
    glrConfidences729,
    glrOverlayLayer,
    engine,
    tongueMetrics,
    isTongueOut,
  ]);

  return (
    <div
      ref={containerRef}
      className="camera-view relative overflow-hidden flex items-center justify-center group"
    >
      {/* Video Element */}
      <video
        ref={videoRef}
        playsInline
        muted
        className={`w-full h-full object-cover ${mirror ? '-scale-x-100' : ''}`}
      />

      {/* Mesh Canvas Overlay */}
      <canvas
        ref={canvasRef}
        className="absolute inset-0 w-full h-full object-cover pointer-events-none"
      />

      {!cameraActive && !cameraError && <div className="camera-off">
        <button disabled={cameraStarting} onClick={startCamera} className="k-btn is-go"><Camera size={18}/>{cameraStarting ? 'Подготовка камеры…' : 'Включить камеру'}</button>
      </div>}
      {cameraActive && <button onClick={stopCamera} className="camera-stop absolute right-2 top-12 z-20 px-2 py-1.5 rounded-xl bg-slate-900/90 text-white text-xs" aria-label="Выключить камеру" title="Выключить камеру"><CameraOff size={16}/></button>}
      {/* Camera Error Message */}
      {cameraError && (
        <div className="camera-error absolute inset-0 bg-slate-950/90 flex flex-col items-center justify-center p-6 text-center z-20">
          <AlertCircle className="w-10 h-10 text-rose-500 mb-3" />
          <h3 className="text-white font-semibold text-sm mb-1">Доступ к камере ограничен</h3>
          <p className="text-slate-400 text-xs max-w-xs mb-4">{cameraError}</p>
          <button
            onClick={startCamera}
            className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-medium shadow-lg transition active:scale-95"
          >
            Повторить попытку
          </button>
        </div>
      )}

      {/* Top Floating Overlay Info Badges */}
      <div className="camera-labels absolute top-2 left-2 right-2 flex items-start justify-between pointer-events-none z-10">
        <div className="flex items-center gap-1.5 pointer-events-auto flex-wrap">
          {/* Tracking Status Badge */}
          <div
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full backdrop-blur-md text-[11px] font-medium border transition-colors ${
              hasFace
                ? 'bg-slate-950/85 border-emerald-500/40 text-emerald-300'
                : 'bg-amber-500/20 border-amber-500/40 text-amber-300'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                hasFace ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'
              }`}
            />
            <span>
              {hasFace
                ? engine === 'glr-v4' && glrLandmarks729
                  ? `GLR v4: 729 точек${glrInferenceMs ? ` • ${glrInferenceMs.toFixed(0)} мс` : ''}`
                  : `Лицо захвачено (${landmarks?.length || 478} точек)`
                : 'Поиск лица...'}
            </span>
          </div>

          {/* Face Fit Quality / Distance Badge */}
          {hasFace && showFitHUD && (
            <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-900/80 border border-slate-700/70 backdrop-blur-md text-[11px]">
              <span className={`font-semibold ${fitDiagnostics.statusColor}`}>
                {fitDiagnostics.statusText}
              </span>
              <span className="text-slate-400 text-[10px]">
                ({fitDiagnostics.qualityScore}%)
              </span>
            </div>
          )}

          {hasFace && opticalMaps && opticalOverlayMap !== 'off' && (
            <button type="button" onClick={onClearOpticalOverlay}
              className="flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-950/85 text-indigo-100 text-[11px]"
              title="Снять наложение карты">
              <Layers className="w-3 h-3" />
              {OPTICAL_OVERLAY_LABELS[opticalOverlayMap]}
              <X className="w-3 h-3" />
            </button>
          )}

          {/* Stream Active Indicator */}
          {isStreaming && (
            <div className="flex items-center gap-1.5 px-2 py-1 rounded-full bg-orange-500/20 border border-orange-500/40 text-orange-300 backdrop-blur-md text-[11px] font-medium animate-pulse">
              <span className="w-1.5 h-1.5 rounded-full bg-orange-400" />
              <span>OSC LIVE</span>
            </div>
          )}

          {/* Tongue Protrusion Indicator */}
          {hasFace && isTongueOut && (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-rose-500/25 border border-rose-400/60 text-rose-200 backdrop-blur-md text-[11px] font-semibold animate-pulse shadow-lg shadow-rose-950/40">
              <span className="text-xs">👅</span>
              <span>Язык {Math.round(tongueScore * 100)}%</span>
            </div>
          )}

          {/* Small, Non-Intrusive Low-Light Warning Badge & Icon */}
          {lighting.isLowLight && (
            <div className="relative group/light">
              <button
                type="button"
                onClick={() => setShowLightDetails((prev) => !prev)}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-500/25 hover:bg-amber-500/35 border border-amber-400/60 text-amber-200 backdrop-blur-md text-[11px] font-medium transition cursor-pointer shadow-lg shadow-amber-950/30 active:scale-95 animate-pulse"
                title="Недостаточно света для точного захвата мимики. Нажмите для подробностей."
              >
                <SunDim className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span className="font-semibold">Мало света</span>
                <span className="text-[10px] text-amber-300/90 font-mono">
                  ({lighting.score}%)
                </span>
              </button>

              {/* Hover Tooltip Preview */}
              <div className="absolute top-full left-0 mt-1.5 hidden group-hover/light:block z-30 w-60 p-2.5 rounded-xl bg-slate-900/95 border border-amber-500/40 shadow-2xl backdrop-blur-xl text-left pointer-events-none transition-all">
                <div className="flex items-center gap-1.5 text-amber-300 font-semibold text-[11px] mb-1">
                  <SunDim className="w-3.5 h-3.5 shrink-0 text-amber-400" />
                  <span>{lighting.statusText}</span>
                </div>
                <p className="text-[10px] text-slate-300 leading-snug mb-1.5">
                  {lighting.recommendation}
                </p>
                <div className="w-full bg-slate-800 rounded-full h-1 overflow-hidden">
                  <div
                    className="bg-amber-400 h-full rounded-full transition-all"
                    style={{ width: `${lighting.score}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[9px] text-amber-400/80 font-mono mt-1">
                  <span>Яркость: {lighting.score}%</span>
                  <span>Рекомендуется &gt; 25%</span>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Quick Calibration Button with Long-Press 5-Second Lock */}
        <div className="pointer-events-auto">
          <CalibrationButton
            onCalibrate={onCalibrate}
            onLockPose={onLockPose}
            onUnlockPose={onUnlockPose}
            isLocked={isLocked}
            lockRemainingMs={lockRemainingMs}
            variant="compact"
          />
        </div>
      </div>

      {/* Floating Low-Light Guidance Popover */}
      {showLightDetails && lighting.isLowLight && (
        <div className="absolute top-12 left-3 right-3 sm:right-auto sm:w-80 z-30 pointer-events-auto bg-slate-900/95 border border-amber-500/50 rounded-2xl p-3.5 shadow-2xl backdrop-blur-xl animate-fade-in text-slate-200">
          <div className="flex items-center justify-between pb-2 mb-2 border-b border-slate-800">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded-lg bg-amber-500/20 border border-amber-500/40 flex items-center justify-center">
                <SunDim className="w-3.5 h-3.5 text-amber-400" />
              </div>
              <div>
                <h4 className="text-xs font-bold text-amber-200">Слабая освещенность</h4>
                <span className="text-[10px] text-slate-400">Влияние на трекинг MediaPipe</span>
              </div>
            </div>
            <button
              onClick={() => setShowLightDetails(false)}
              className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
              title="Закрыть"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="space-y-2 text-[11px]">
            <div>
              <div className="flex justify-between items-center text-slate-300 text-[10px] mb-1">
                <span>Яркость сенсора камеры:</span>
                <span className="font-mono font-bold text-amber-300">{lighting.score}%</span>
              </div>
              <div className="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
                <div
                  className="h-full bg-amber-400 rounded-full transition-all"
                  style={{ width: `${Math.max(5, lighting.score)}%` }}
                />
              </div>
            </div>

            <p className="text-[11px] text-slate-200 leading-snug">
              {lighting.recommendation}
            </p>

            <ul className="text-[10px] text-slate-400 space-y-1 list-disc pl-3.5 pt-1">
              <li>Включите настольную лампу или увеличьте яркость монитора</li>
              <li>Избегайте ярких окон позади вас (силуэтный эффект)</li>
              <li>При слабом освещении возможны рывки бровей и микровыражений губ</li>
            </ul>

            <button
              onClick={() => setShowLightDetails(false)}
              className="w-full mt-2 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-200 text-xs font-semibold border border-amber-500/40 transition active:scale-95"
            >
              Понятно
            </button>
          </div>
        </div>
      )}

      {/* Floating 5-Second Pose Lock Banner */}
      {isLocked && (
        <div className="absolute top-12 left-3 right-3 z-20 pointer-events-auto flex items-center justify-between p-2 rounded-xl bg-amber-500/25 border border-amber-400/50 backdrop-blur-md text-amber-200 shadow-xl shadow-amber-950/40 animate-fade-in">
          <div className="flex items-center gap-2">
            <Lock className="w-4 h-4 text-amber-300 animate-pulse shrink-0" />
            <div className="text-[11px] leading-tight">
              <span className="font-bold text-amber-100">Поза зафиксирована на 5с: </span>
              <span className="text-amber-200 font-mono font-bold">
                {(lockRemainingMs / 1000).toFixed(1)}с
              </span>
              <span className="text-[10px] text-amber-300/80 block">
                Поправьте посадку / кресло — калибровка сохранена
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onUnlockPose}
            className="px-2.5 py-1 rounded-lg bg-amber-500/30 hover:bg-amber-500/50 text-amber-100 text-[11px] font-semibold transition shrink-0 ml-2"
          >
            Снять
          </button>
        </div>
      )}

      {/* Quick Settings Drawer for 3D Face Mesh Overlay */}
      {showSettingsDrawer && (
        <div className="absolute inset-x-3 bottom-14 z-30 pointer-events-auto bg-slate-900/95 border border-cyan-500/30 rounded-2xl p-3.5 shadow-2xl backdrop-blur-xl animate-fade-in max-w-md mx-auto">
          <div className="flex items-center justify-between mb-3 pb-2 border-b border-slate-800">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded-lg bg-cyan-500/20 border border-cyan-500/40 flex items-center justify-center">
                <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
              </div>
              <span className="text-xs font-bold text-white tracking-wide">
                Настройки 3D-маски и сетки лица
              </span>
            </div>
            <button
              onClick={() => setShowSettingsDrawer(false)}
              className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
              title="Закрыть настройки"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="space-y-3 text-[11px]">
            {/* Mode selection */}
            <div>
              <label className="text-slate-400 font-medium block mb-1.5">
                Режим отображения маски:
              </label>
              <div className="grid grid-cols-2 gap-1.5">
                <button
                  onClick={() => setMeshMode('full')}
                  className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border font-medium transition ${
                    meshMode === 'full'
                      ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40 shadow-sm'
                      : 'bg-slate-800/60 text-slate-300 border-slate-700/60 hover:bg-slate-800'
                  }`}
                >
                  <Grid3X3 className="w-3.5 h-3.5" />
                  <span>3D-сетка</span>
                </button>

                <button
                  onClick={() => setMeshMode('cyber')}
                  className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border font-medium transition ${
                    meshMode === 'cyber'
                      ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40 shadow-sm'
                      : 'bg-slate-800/60 text-slate-300 border-slate-700/60 hover:bg-slate-800'
                  }`}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>3D Кибер-маска</span>
                </button>

                <button
                  onClick={() => setMeshMode('contours')}
                  className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border font-medium transition ${
                    meshMode === 'contours'
                      ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40 shadow-sm'
                      : 'bg-slate-800/60 text-slate-300 border-slate-700/60 hover:bg-slate-800'
                  }`}
                >
                  <Layers className="w-3.5 h-3.5" />
                  <span>Контуры лица</span>
                </button>

                <button
                  onClick={() => setMeshMode('points')}
                  className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border font-medium transition ${
                    meshMode === 'points'
                      ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40 shadow-sm'
                      : 'bg-slate-800/60 text-slate-300 border-slate-700/60 hover:bg-slate-800'
                  }`}
                >
                  <Crosshair className="w-3.5 h-3.5" />
                  <span>Точки захвата</span>
                </button>
              </div>
            </div>

            {/* Opacity slider */}
            <div>
              <div className="flex items-center justify-between text-slate-400 mb-1">
                <span>Прозрачность маски поверх видео:</span>
                <span className="font-mono text-cyan-300">
                  {Math.round(meshOpacity * 100)}%
                </span>
              </div>
              <input
                type="range"
                min="0.2"
                max="1.0"
                step="0.05"
                value={meshOpacity}
                onChange={(e) => setMeshOpacity(parseFloat(e.target.value))}
                className="w-full accent-cyan-500 bg-slate-800 h-1.5 rounded-lg appearance-none cursor-pointer"
              />
            </div>

            {engine === 'glr-v4' && (
              <div>
                <label className="text-slate-400 font-medium block mb-1.5">Точки Google GLR v4:</label>
                <div className="grid grid-cols-3 gap-1.5">
                  {([{ id: 'all729', label: 'Все 729' }, { id: 'tongue66', label: 'Язык (66)' },
                     { id: 'confidence', label: 'Уверенность' }] as const).map((layer) => (
                    <button key={layer.id} type="button" onClick={() => setGlrOverlayLayer(layer.id)}
                      className={`px-2 py-1 rounded-lg border text-[10px] font-semibold transition ${
                        glrOverlayLayer === layer.id
                          ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/50'
                          : 'bg-slate-800/60 text-slate-400 border-slate-700/60 hover:text-white'}`}>
                      {layer.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Color Palette theme */}
            <div>
              <label className="text-slate-400 font-medium block mb-1.5">
                Цветовая схема сетки:
              </label>
              <div className="flex items-center gap-1.5">
                {(Object.keys(COLOR_THEMES) as MeshColorTheme[]).map((themeKey) => {
                  const t = COLOR_THEMES[themeKey];
                  const isSelected = colorTheme === themeKey;
                  return (
                    <button
                      key={themeKey}
                      onClick={() => setColorTheme(themeKey)}
                      className={`flex-1 flex flex-col items-center p-1.5 rounded-lg border transition ${
                        isSelected
                          ? 'bg-slate-800 border-cyan-400 shadow-md ring-1 ring-cyan-400'
                          : 'bg-slate-800/50 border-slate-700/50 hover:bg-slate-800 text-slate-400'
                      }`}
                      title={t.name}
                    >
                      <span
                        className="w-3.5 h-3.5 rounded-full border border-black/40 mb-1"
                        style={{ backgroundColor: t.primary }}
                      />
                      <span className="text-[9px] truncate max-w-full font-medium">
                        {themeKey === 'cyan'
                          ? 'Циан'
                          : themeKey === 'emerald'
                          ? 'Матрица'
                          : themeKey === 'purple'
                          ? 'Неон'
                          : themeKey === 'amber'
                          ? 'Золото'
                          : 'Белый'}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Toggle checkboxes */}
            <div className="grid grid-cols-2 gap-2 pt-1 border-t border-slate-800/80">
              <label className="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
                <input
                  type="checkbox"
                  checked={showAllPoints}
                  onChange={(e) => setShowAllPoints(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-800 text-cyan-500 focus:ring-0"
                />
                <span>Все 478 точек</span>
              </label>

              <label className="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
                <input
                  type="checkbox"
                  checked={showAnchors}
                  onChange={(e) => setShowAnchors(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-800 text-cyan-500 focus:ring-0"
                />
                <span>Реперные маркеры</span>
              </label>

              <label className="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
                <input
                  type="checkbox"
                  checked={showGizmo}
                  onChange={(e) => setShowGizmo(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-800 text-cyan-500 focus:ring-0"
                />
                <span>3D Оси вращения</span>
              </label>

              <label className="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
                <input
                  type="checkbox"
                  checked={showFitHUD}
                  onChange={(e) => setShowFitHUD(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-800 text-cyan-500 focus:ring-0"
                />
                <span>Рамка попадания</span>
              </label>
            </div>

            {/* Live Camera Lighting Meter */}
            <div className="pt-2 border-t border-slate-800/80">
              <div className="flex items-center justify-between text-slate-300 text-[10px] mb-1">
                <span className="flex items-center gap-1.5 font-medium">
                  <SunDim
                    className={`w-3.5 h-3.5 ${
                      lighting.isLowLight ? 'text-amber-400' : 'text-cyan-400'
                    }`}
                  />
                  Освещенность камеры:
                </span>
                <span
                  className={`font-mono font-bold ${
                    lighting.isLowLight ? 'text-amber-300' : 'text-cyan-300'
                  }`}
                >
                  {lighting.score}% • {lighting.statusText}
                </span>
              </div>
              <div className="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    lighting.isLowLight ? 'bg-amber-400' : 'bg-cyan-400'
                  }`}
                  style={{ width: `${Math.max(5, lighting.score)}%` }}
                />
              </div>
              {lighting.recommendation && (
                <p
                  className={`text-[10px] mt-1 ${
                    lighting.isLowLight ? 'text-amber-300/90' : 'text-slate-400'
                  }`}
                >
                  {lighting.recommendation}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Bottom Floating Controls Bar */}
      <div className="camera-dock">
        {/* Left tools: Switch camera, Mirror & Face Mesh Mode Controls */}
        <div className="flex items-center gap-1 bg-slate-900/85 backdrop-blur-md p-1 rounded-xl border border-slate-800 shadow-lg">
          <button
            onClick={() =>
              { stopCamera();setFacingMode((prev) => (prev === 'user' ? 'environment' : 'user')); }
            }
            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white transition"
            title="Переключить камеру (фронтальная / задняя)"
          >
            <SwitchCamera className="w-4 h-4" />
          </button>

          <button
            onClick={onToggleMirror}
            className={`p-1.5 rounded-lg transition ${
              mirror
                ? 'bg-cyan-500/20 text-cyan-300'
                : 'hover:bg-slate-800 text-slate-400 hover:text-slate-200'
            }`}
            title="Зеркальный режим"
          >
            <FlipHorizontal className="w-4 h-4" />
          </button>

          {/* Toggle Mesh Visibility */}
          <button
            onClick={() => setShowMesh(!showMesh)}
            className={`p-1.5 rounded-lg transition flex items-center gap-1 ${
              showMesh
                ? 'bg-cyan-500/20 text-cyan-300'
                : 'hover:bg-slate-800 text-slate-400 hover:text-slate-200'
            }`}
            title="Включить / отключить 3D сетку лица"
          >
            {showMesh ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />}
          </button>

          {/* Mesh Mode Quick Toggle Button */}
          {showMesh && (
            <button
              onClick={() => {
                const modes: MeshMode[] = ['full', 'cyber', 'contours', 'points'];
                const nextIdx = (modes.indexOf(meshMode) + 1) % modes.length;
                setMeshMode(modes[nextIdx]);
              }}
              className="px-2 py-1 rounded-lg bg-slate-800/80 hover:bg-slate-700/80 text-cyan-300 hover:text-cyan-200 text-[11px] font-semibold flex items-center gap-1 transition"
              title="Переключить режим маски (3D Сетка / Кибер-маска / Контуры / Точки)"
            >
              {meshMode === 'full' && <Grid3X3 className="w-3 h-3" />}
              {meshMode === 'cyber' && <Sparkles className="w-3 h-3" />}
              {meshMode === 'contours' && <Layers className="w-3 h-3" />}
              {meshMode === 'points' && <Crosshair className="w-3 h-3" />}
              <span>
                {meshMode === 'full'
                  ? '3D Сетка'
                  : meshMode === 'cyber'
                  ? 'Кибер'
                  : meshMode === 'contours'
                  ? 'Контуры'
                  : 'Точки'}
              </span>
            </button>
          )}

          {/* Mesh Settings Popover Toggle */}
          <button
            onClick={() => setShowSettingsDrawer((prev) => !prev)}
            className={`p-1.5 rounded-lg transition ${
              showSettingsDrawer
                ? 'bg-cyan-500 text-slate-950 font-bold'
                : 'hover:bg-slate-800 text-slate-400 hover:text-cyan-300'
            }`}
            title="Настройки 3D-маски (прозрачность, цвет, точки, оси)"
          >
            <Sliders className="w-4 h-4" />
          </button>
        </div>

        {/* Right tools: WakeLock & Fullscreen */}
        <div className="flex items-center gap-1 bg-slate-900/85 backdrop-blur-md p-1 rounded-xl border border-slate-800 shadow-lg">
          <button
            onClick={toggleWakeLock}
            className={`p-1.5 rounded-lg transition ${
              wakeLockActive
                ? 'bg-amber-500/20 text-amber-300'
                : 'hover:bg-slate-800 text-slate-400 hover:text-slate-200'
            }`}
            title={
              wakeLockActive
                ? 'Экран не гаснет (Активно)'
                : 'Держать экран включенным (WakeLock)'
            }
          >
            {wakeLockActive ? <Sun className="w-4 h-4" /> : <SunMoon className="w-4 h-4" />}
          </button>

          <button
            onClick={toggleFullscreen}
            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white transition"
            title="Полноэкранный режим"
          >
            {isFullscreen ? (
              <Minimize2 className="w-4 h-4" />
            ) : (
              <Maximize2 className="w-4 h-4" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
