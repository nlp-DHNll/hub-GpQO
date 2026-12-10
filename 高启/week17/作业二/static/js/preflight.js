"use strict";

(() => {
  let activeCleanup = null;
  let generation = 0;
  window.addEventListener("pagehide", () => {
    generation++;
    if (activeCleanup) activeCleanup();
  });

  async function checkDevices({ durationMs = 8000, playTone = false, onLevel = () => {}, onProgress = () => {} } = {}) {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw new Error("麦克风需要 HTTPS 或 localhost 安全页面，以及支持录音的浏览器。");
    }
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context || !new Audio().canPlayType("audio/ogg; codecs=opus")) {
      throw new Error("当前浏览器不支持所需的音频录制或 Ogg Opus 播放。");
    }
    if (activeCleanup) throw new Error("设备检测正在进行，请稍候。");
    const token = generation;
    let stream, context, source, oscillator, gain, timer, cleaned = false, peak = 0;
    function cleanup() {
      if (cleaned) return;
      cleaned = true;
      clearInterval(timer);
      if (oscillator) { try { oscillator.stop(); oscillator.disconnect(); } catch (_) {} }
      if (source) source.disconnect();
      if (gain) gain.disconnect();
      if (stream) stream.getTracks().forEach(track => track.stop());
      if (context) context.close().catch(() => {});
      activeCleanup = null;
    }
    // 先占用检测状态，权限提示尚未返回时也不能并发申请设备。
    activeCleanup = cleanup;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } });
      if (token !== generation) {
        stream.getTracks().forEach(track => track.stop());
        throw new Error("页面已离开，设备检测已取消。");
      }
      context = new Context();
      await context.resume();
      source = context.createMediaStreamSource(stream);
      const analyser = context.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      // 权限和音频初始化完成后才计时，给用户听完提示音再开口的时间。
      const startedAt = Date.now();
      let lastRemaining;
      const sample = () => {
        analyser.getByteTimeDomainData(samples);
        let current = 0;
        for (const value of samples) current = Math.max(current, Math.abs(value - 128) / 128);
        peak = Math.max(peak, current);
        onLevel(current);
        const remaining = Math.max(0, Math.ceil((durationMs - (Date.now() - startedAt)) / 1000));
        if (remaining !== lastRemaining) {
          lastRemaining = remaining;
          onProgress(remaining);
        }
      };
      sample();
      timer = setInterval(sample, 80);
      if (playTone) {
        oscillator = context.createOscillator();
        gain = context.createGain();
        oscillator.frequency.value = 440;
        gain.gain.value = 0.06;
        oscillator.connect(gain);
        gain.connect(context.destination);
        oscillator.start();
        oscillator.stop(context.currentTime + 0.3);
      }
      await new Promise(resolve => setTimeout(resolve, durationMs));
      if (token !== generation) throw new Error("设备检测已取消。");
      if (lastRemaining !== 0) onProgress(0);
      return { peak };
    } catch (error) {
      if (error.name === "NotAllowedError") throw new Error("麦克风权限被拒绝，请在浏览器中允许访问后重新检测。");
      throw error;
    } finally {
      cleanup();
    }
  }

  window.InterviewPreflight = { checkDevices };
})();
