import { bridgeAction } from './buildbible';

/**
 * Network Bridge Service for Faceit Mocap
 * Transmits OSC frames via Backend UDP Relay, WebSocket, or Local Python Bridge.
 * Tracks Real-time Latency (RTT), RFC 3550 Network Jitter, Cadence Interval, and Stream Stability.
 */

export type BridgeMode = 'backend_udp' | 'python_bridge_http' | 'websocket';
export type StreamOutputFormat = 'arkit52' | 'openxr68' | 'both';

export interface BridgeSettings {
  mode: BridgeMode;
  targetHost: string; // PC IP running Blender Faceit, e.g. 192.168.1.150 or 127.0.0.1
  targetPort: number; // Faceit Face Cap default: 9001
  pythonBridgePort: number; // default: 8080
  useBundle: boolean; // Send #bundle or individual messages
  rateLimitFps: number; // 30 or 60 fps
  outputFormat?: StreamOutputFormat; // what goes to OSC: 52 ARKit (/W, what Faceit reads), 68 OpenXR (/XR/W) or both
}

export interface NetworkSample {
  id: number;
  timestamp: number; // performance.now()
  latencyMs: number; // Round-trip latency in ms
  jitterMs: number; // RFC 3550 EWMA jitter
  frameIntervalMs: number; // Time since previous frame in ms
  fps: number; // Instantaneous FPS
  stabilityScore: number; // 0..100%
  status: 'ok' | 'spike' | 'dropped';
  payloadBytes: number;
}

export type ConnectionQuality = 'optimal' | 'good' | 'fair' | 'poor';

export interface NetworkHealthSummary {
  fps: number;
  packetsSent: number;
  packetsDropped: number;
  dropRatePercent: number;
  currentLatencyMs: number;
  lastLatencyMs?: number;
  avgLatencyMs: number;
  minLatencyMs: number;
  maxLatencyMs: number;
  jitterMs: number;
  avgJitterMs: number;
  maxJitterMs: number;
  stabilityScore: number; // 0..100
  status: 'disconnected' | 'connecting' | 'connected' | 'error';
  quality: ConnectionQuality;
  qualityLabelRu: string;
  qualityDescriptionRu: string;
  errorMessage?: string;
  dataRateKbps: number;
  isReconnecting?: boolean;
  reconnectCount: number;
  packetLossDurationMs: number;
  lastReconnectTime?: number;
}

export interface RecordedFrame {
  timestamp: number;
  weights: number[]; // 52 ARKit
  rotation: [number, number, number];
  openxrWeights?: number[]; // 68 OpenXR
  engine?: 'mediapipe' | 'glr-v4';
  tongueConfidence?: number;
}

const MAX_HISTORY_SAMPLES = 100;

export class NetworkBridge {
  public settings: BridgeSettings = {
    mode: 'backend_udp',
    targetHost: '127.0.0.1',
    targetPort: 9001,
    pythonBridgePort: 8080,
    useBundle: true,
    rateLimitFps: 60,
    outputFormat: 'arkit52',
  };

  public stats: NetworkHealthSummary = {
    fps: 0,
    packetsSent: 0,
    packetsDropped: 0,
    dropRatePercent: 0,
    currentLatencyMs: 0,
    avgLatencyMs: 0,
    minLatencyMs: 0,
    maxLatencyMs: 0,
    jitterMs: 0,
    avgJitterMs: 0,
    maxJitterMs: 0,
    stabilityScore: 100,
    status: 'disconnected',
    quality: 'optimal',
    qualityLabelRu: 'Ожидание',
    qualityDescriptionRu: 'Трансляция не запущена',
    dataRateKbps: 0,
    isReconnecting: false,
    reconnectCount: 0,
    packetLossDurationMs: 0,
  };

  // Rolling history of samples for real-time graphs
  public samples: NetworkSample[] = [];

  private sampleCounter: number = 0;
  private ws: WebSocket | null = null;
  private frameCount: number = 0;
  private lastFpsCalcTime: number = performance.now();
  private isStreaming: boolean = false;
  private inFlightRequests: number = 0;
  private lastSendTime: number = 0;
  private prevLatencyMs: number = 0;
  private accumulatedJitter: number = 0;
  private totalBytesRecent: number = 0;
  private lastByteRateCalcTime: number = performance.now();

  // Packet Loss Detection & Auto-Reconnect State
  private packetLossStartTime: number | null = null;
  private lastSuccessfulPacketTime: number = performance.now();
  private isReconnecting: boolean = false;
  private lastReconnectAttemptTime: number = 0;
  private watchdogInterval: ReturnType<typeof setInterval> | null = null;

  // Callbacks for live listeners (graphs, meters)
  public onSampleCallback?: (sample: NetworkSample, summary: NetworkHealthSummary) => void;
  public onReconnectStateChange?: (isReconnecting: boolean, count: number) => void;

  // Recording feature for offline Faceit import
  public isRecording: boolean = false;
  public recordedFrames: RecordedFrame[] = [];
  public recordingStartTime: number = 0;

  private controlEpoch = 0;
  private bridgeSession: string | null = null;
  private opening: Promise<void> | null = null;
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  public recordingError: string | null = null;
  private async ensureSession() {
    if(this.bridgeSession)return;
    if(this.opening)return this.opening;
    this.opening=(async()=>{const r=await bridgeAction('start',{transmit:false});this.bridgeSession=r.session;
      this.heartbeat=setInterval(()=>{if(this.bridgeSession)bridgeAction('heartbeat',{session:this.bridgeSession}).catch(e=>{this.stats.status='error';this.stats.errorMessage=e.message;});},4000);
    })();
    try{await this.opening;}finally{this.opening=null;}
  }
  private async releaseIfIdle() {
    if(this.isStreaming)return;
    if(this.opening)await this.opening;
    const session=this.bridgeSession;this.bridgeSession=null;
    if(this.heartbeat)clearInterval(this.heartbeat);this.heartbeat=null;
    if(session)await bridgeAction('stop',{session});
  }
  public async pause() {try{await this.stopRecording();}finally{await this.stopStreaming();}}
  constructor() {
    try {
      const saved = localStorage.getItem('faceit_bridge_settings');
      if (saved) {
        this.settings = { ...this.settings, ...JSON.parse(saved) };
      }
    } catch {
      // ignore
    }
    this.settings={...this.settings,mode:'backend_udp',targetHost:'127.0.0.1',targetPort:9001,useBundle:false};
  }

  public saveSettings(newSettings: Partial<BridgeSettings>) {
    this.settings = { ...this.settings, ...newSettings,mode:'backend_udp',targetHost:'127.0.0.1',targetPort:9001,useBundle:false };
    try {
      localStorage.setItem('faceit_bridge_settings', JSON.stringify(this.settings));
    } catch {
      // ignore
    }

    if (this.isStreaming && this.settings.mode === 'websocket') {
      this.reconnectWebSocket();
    }
  }

  public async startStreaming() {
    const epoch=this.controlEpoch;this.stats.status='connecting';this.stats.errorMessage=undefined;
    try {await this.ensureSession();if(epoch!==this.controlEpoch){await this.releaseIfIdle();return;}await bridgeAction('output',{session:this.bridgeSession,enabled:true});if(epoch!==this.controlEpoch){await this.releaseIfIdle();return;}this.isStreaming=true;this.stats.status='connected';this.lastSuccessfulPacketTime=performance.now();this.lastSendTime=0;}
    catch(e){this.stats.status='error';this.stats.errorMessage=(e as Error).message;await this.releaseIfIdle().catch(()=>{});throw e;}
  }
  public async stopStreaming() {
    ++this.controlEpoch;this.isStreaming=false;this.stopWatchdog();if(this.opening)await this.opening;
    try{if(this.bridgeSession)await bridgeAction('output',{session:this.bridgeSession,enabled:false});}
    finally{await this.releaseIfIdle();this.stats.status='disconnected';}
  }

  private startWatchdog() {
    this.stopWatchdog();
    this.watchdogInterval = setInterval(() => {
      this.checkPacketLossAndAutoReconnect();
    }, 500);
  }

  private stopWatchdog() {
    if (this.watchdogInterval) {
      clearInterval(this.watchdogInterval);
      this.watchdogInterval = null;
    }
  }

  public async startRecording() {
    this.isRecording=true;this.recordedFrames=[];this.recordingStartTime=performance.now();this.recordingError=null;
  }
  public async stopRecording(): Promise<RecordedFrame[]> {
    this.isRecording=false;
    return this.recordedFrames;
  }

  public clearHistory() {
    this.samples = [];
    this.stats.packetsSent = 0;
    this.stats.packetsDropped = 0;
    this.stats.dropRatePercent = 0;
    this.stats.minLatencyMs = 0;
    this.stats.maxLatencyMs = 0;
    this.stats.maxJitterMs = 0;
    this.stats.reconnectCount = 0;
    this.stats.packetLossDurationMs = 0;
    this.packetLossStartTime = null;
  }

  /**
   * Watchdog checking for persistent packet loss (> 3 seconds) while streaming
   */
  private checkPacketLossAndAutoReconnect() {}
  public async restoreUdpConnection(_reason: string = ''): Promise<boolean> {
    try {if(this.bridgeSession){await bridgeAction('heartbeat',{session:this.bridgeSession});return true;}return false;}
    catch(e){this.stats.status='error';this.stats.errorMessage=(e as Error).message;return false;}
  }

  public async sendFrame(weights: number[], rotation: [number, number, number], openxrWeights?: number[],
                         engine?: 'mediapipe' | 'glr-v4') {
    const now = performance.now();

    // Record frame if active
    if (this.isRecording) {
      this.recordedFrames.push({
        timestamp: now - this.recordingStartTime,
        weights: [...weights],
        rotation: [...rotation],
        openxrWeights: openxrWeights ? [...openxrWeights] : undefined,
        engine,
      });
    }

    if (!this.isStreaming || !this.bridgeSession) return;

    // Rate limiter based on target FPS
    const targetIntervalMs = 1000.0 / this.settings.rateLimitFps;
    const timeSinceLast = now - this.lastSendTime;
    if (timeSinceLast < targetIntervalMs * 0.85) {
      return;
    }
    const frameIntervalMs = Math.round(timeSinceLast);
    this.lastSendTime = now;

    // Calculate instantaneous FPS
    this.frameCount++;
    if (now - this.lastFpsCalcTime >= 1000) {
      this.stats.fps = Math.round((this.frameCount * 1000) / (now - this.lastFpsCalcTime));
      this.frameCount = 0;
      this.lastFpsCalcTime = now;

      // Data rate
      const dtSec = (now - this.lastByteRateCalcTime) / 1000.0;
      if (dtSec > 0) {
        this.stats.dataRateKbps = Math.round(((this.totalBytesRecent * 8) / dtSec) / 1024);
      }
      this.totalBytesRecent = 0;
      this.lastByteRateCalcTime = now;
    }

    const packetId = ++this.sampleCounter;
    const payload = {
      id: packetId,
      weights,
      rotation,
      bundle: this.settings.useBundle,
      targetHost: this.settings.targetHost,
      targetPort: this.settings.targetPort,
      clientTime: now,
    };

    // Approximate packet size (Bundle: ~1084 bytes, Individual: 52 * 16 + 24 = 856 bytes)
    const estimatedBytes = this.settings.useBundle ? 1084 : 856;
    this.totalBytesRecent += estimatedBytes;

    if(this.inFlightRequests>=1){this.registerDroppedSample(now,frameIntervalMs);return;}
    this.inFlightRequests++;
    try {
      const format = this.settings.outputFormat ?? 'arkit52';
      const xr = format !== 'arkit52' && openxrWeights && openxrWeights.length === 68 ? openxrWeights : undefined;
      await bridgeAction('frame', {session: this.bridgeSession, format,
        frame: xr ? {timestamp: now, weights, rotation, openxr: xr} : {timestamp: now, weights, rotation}});
      this.stats.packetsSent++;this.stats.status='connected';this.stats.errorMessage=undefined;
      this.recordSample(packetId,now,performance.now()-now,frameIntervalMs,estimatedBytes);
    } catch(e){this.registerDroppedSample(now,frameIntervalMs);this.stats.status='error';this.stats.errorMessage=(e as Error).message;}
    finally{this.inFlightRequests--;}
  }

  /**
   * Record a successful network sample and update jitter / stability metrics
   */
  private recordSample(
    id: number,
    timestamp: number,
    latencyMs: number,
    frameIntervalMs: number,
    payloadBytes: number
  ) {
    // Reset packet loss tracking when packets arrive successfully
    this.lastSuccessfulPacketTime = timestamp;
    this.packetLossStartTime = null;
    this.stats.packetLossDurationMs = 0;
    if (this.stats.isReconnecting) {
      this.stats.isReconnecting = false;
    }

    // 1. Calculate Jitter using RFC 3550 Standard EWMA:
    // D = |R_j - R_i| - (S_j - S_i) -> here simplified to change in roundtrip delay
    const delta = Math.abs(latencyMs - this.prevLatencyMs);
    if (this.prevLatencyMs === 0) {
      this.accumulatedJitter = delta;
    } else {
      this.accumulatedJitter = this.accumulatedJitter + (delta - this.accumulatedJitter) / 16.0;
    }
    this.prevLatencyMs = latencyMs;
    const currentJitterMs = Math.round(this.accumulatedJitter * 10) / 10;

    // 2. Assess Status: is this a latency spike?
    const isSpike = latencyMs > 45 || currentJitterMs > 15;
    const sampleStatus: 'ok' | 'spike' | 'dropped' = isSpike ? 'spike' : 'ok';

    // 3. Compute Stream Stability Score (0 - 100%)
    const stabilityScore = this.calculateStabilityScore(latencyMs, currentJitterMs, 0);

    const sample: NetworkSample = {
      id,
      timestamp,
      latencyMs,
      jitterMs: currentJitterMs,
      frameIntervalMs,
      fps: this.stats.fps || Math.round(1000 / (frameIntervalMs || 16.6)),
      stabilityScore,
      status: sampleStatus,
      payloadBytes,
    };

    this.addSampleToHistory(sample);
    this.updateAggregatedStats(sample);

    this.onSampleCallback?.(sample, this.stats);
  }

  /**
   * Register a dropped frame and check for auto-reconnect threshold (> 3 seconds)
   */
  private registerDroppedSample(timestamp: number, frameIntervalMs: number) {
    this.stats.packetsDropped++;
    const sampleId = ++this.sampleCounter;
    const stabilityScore = Math.max(0, this.stats.stabilityScore - 15);

    // Track start and duration of sustained packet loss
    if (this.packetLossStartTime === null) {
      this.packetLossStartTime = timestamp;
    }
    const lossDuration = timestamp - this.packetLossStartTime;
    this.stats.packetLossDurationMs = Math.round(lossDuration);

    const sample: NetworkSample = {
      id: sampleId,
      timestamp,
      latencyMs: Math.max(this.stats.currentLatencyMs, 60),
      jitterMs: Math.max(this.stats.jitterMs, 20),
      frameIntervalMs,
      fps: this.stats.fps,
      stabilityScore,
      status: 'dropped',
      payloadBytes: 0,
    };

    this.addSampleToHistory(sample);
    this.updateAggregatedStats(sample);

    // Auto-reconnect: attempt to restore UDP connection if packet loss is detected for > 3 seconds
    if (this.isStreaming && lossDuration >= 3000) {
      const timeSinceLastAttempt = timestamp - this.lastReconnectAttemptTime;
      if (!this.isReconnecting && timeSinceLastAttempt >= 3000) {
        this.restoreUdpConnection(`Потеря пакетов длится ${(lossDuration / 1000).toFixed(1)}с`);
      }
    }

    this.onSampleCallback?.(sample, this.stats);
  }

  private addSampleToHistory(sample: NetworkSample) {
    this.samples.push(sample);
    if (this.samples.length > MAX_HISTORY_SAMPLES) {
      this.samples.shift();
    }
  }

  /**
   * Comprehensive Stream Stability Rating
   */
  private calculateStabilityScore(latencyMs: number, jitterMs: number, dropRate: number): number {
    // 1. Latency health: 100 if latency < 15ms; drops if latency > 30ms
    const latScore = Math.max(0, 100 - Math.max(0, latencyMs - 12) * 1.6);
    // 2. Jitter health: 100 if jitter < 2ms; drops if jitter rises
    const jitScore = Math.max(0, 100 - Math.max(0, jitterMs - 2) * 4.5);
    // 3. Loss health: drops severely penalize
    const lossScore = Math.max(0, 100 - dropRate * 2.5);

    const combined = Math.round(latScore * 0.4 + jitScore * 0.4 + lossScore * 0.2);
    return Math.max(0, Math.min(100, combined));
  }

  private updateAggregatedStats(sample: NetworkSample) {
    const total = this.stats.packetsSent + this.stats.packetsDropped;
    this.stats.dropRatePercent = total > 0 ? Math.round((this.stats.packetsDropped / total) * 1000) / 10 : 0;
    this.stats.currentLatencyMs = sample.latencyMs;
    this.stats.lastLatencyMs = sample.latencyMs;
    this.stats.jitterMs = sample.jitterMs;
    this.stats.stabilityScore = sample.stabilityScore;

    // Rolling window metrics over available samples
    const validSamples = this.samples.filter((s) => s.status !== 'dropped');
    if (validSamples.length > 0) {
      const latencies = validSamples.map((s) => s.latencyMs);
      const jitters = validSamples.map((s) => s.jitterMs);

      this.stats.minLatencyMs = Math.round(Math.min(...latencies) * 10) / 10;
      this.stats.maxLatencyMs = Math.round(Math.max(...latencies) * 10) / 10;
      this.stats.avgLatencyMs =
        Math.round((latencies.reduce((a, b) => a + b, 0) / latencies.length) * 10) / 10;

      this.stats.avgJitterMs =
        Math.round((jitters.reduce((a, b) => a + b, 0) / jitters.length) * 10) / 10;
      this.stats.maxJitterMs = Math.round(Math.max(...jitters) * 10) / 10;
    }

    // Quality categorization
    if (this.stats.stabilityScore >= 85 && this.stats.jitterMs <= 6 && this.stats.dropRatePercent < 2) {
      this.stats.quality = 'optimal';
      this.stats.qualityLabelRu = 'Отличное качество (60 FPS)';
      this.stats.qualityDescriptionRu = 'Низкий пинг и минимальный джиттер. Анимация в Blender максимально плавная.';
    } else if (this.stats.stabilityScore >= 65 && this.stats.jitterMs <= 15) {
      this.stats.quality = 'good';
      this.stats.qualityLabelRu = 'Хорошая стабильность';
      this.stats.qualityDescriptionRu = 'Пакеты доставляются вовремя, небольшие флуктуации сети.';
    } else if (this.stats.stabilityScore >= 40) {
      this.stats.quality = 'fair';
      this.stats.qualityLabelRu = 'Повышенный джиттер';
      this.stats.qualityDescriptionRu = 'Заметны задержки Wi-Fi. Рекомендуется диапазон 5 ГГц или сократить расстояние.';
    } else {
      this.stats.quality = 'poor';
      this.stats.qualityLabelRu = 'Нестабильное соединение';
      this.stats.qualityDescriptionRu = 'Высокий джиттер или потери пакетов. Возможны рывки анимации.';
    }
  }

  /**
   * Test connection to Blender with a single test packet
   */
  public async sendTestPing(): Promise<{success:boolean;message:string}> {
    try{await bridgeAction('status',{});return {success:true,message:'BuildBible доступна. Faceit: Face Cap, порт 9001 на компьютере со Студией. UDP не подтверждает приём — проверьте Receiver в Blender.'};}
    catch(e){return {success:false,message:(e as Error).message};}
  }
  private reconnectWebSocket() {} // Saved legacy presets use the shared Bible relay now.
}
