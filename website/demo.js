// A local illustration of dictation, never a microphone or network client.
(() => {
  const demo = document.querySelector('.demo');
  const get = selector => demo.querySelector(selector);
  const canvas = get('.capsule');
  const context = canvas.getContext('2d');
  const frames = get('.frames');
  const quote = get('.quote');
  const label = get('.result-label span');
  const check = get('.result-label svg');
  const result = get('.result');
  const hint = get('.hint');
  const controls = get('.controls');
  const toggle = get('#toggle');
  const replay = get('#replay');
  const line = get('.line');
  const paper = get('.paper');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const examples = [
    { parts: ['嗯，', result.textContent], text: result.textContent },
    { parts: ['请把', '请把 Vonli 的设计稿发给小林。'], text: '请把 Vonli 的设计稿发给小林。' },
    { parts: ['Um, ', 'send the PDF to Alex by 4 PM.'], text: 'Send the PDF to Alex by 4 PM.' },
  ];
  const duration = 10800;
  let reduced = false;
  let example = 0;
  let elapsed = 440;
  let visible = false;
  let paused = false;
  let request = 0;
  let previous = null;
  let lastFrame = -1;
  let visibleLetters = 0;
  let resultVisible = false;
  let letters = [];
  let cut;

  function showExample() {
    const sample = examples[example];
    quote.replaceChildren();
    letters = [];
    sample.parts.forEach((text, index) => {
      const part = document.createElement('span');
      if (index === 0) {
        part.dataset.cut = '';
        cut = part;
      }
      for (const letter of text) {
        const node = document.createElement('span');
        node.textContent = letter;
        letters.push(node);
        part.append(node);
      }
      quote.append(part);
    });
    result.textContent = sample.text;
    get('.sr-only').textContent = '口述“' + sample.parts.join('') + '”整理后填入“' + sample.text + '”';
    lastFrame = -1;
    visibleLetters = 0;
    resultVisible = false;
  }

  // Read the centre cuts of each sprite once. The matte follows the capsule
  // as it contracts into three bars, even when the light is still.
  const surface = get('.surface');
  const { width, height } = canvas;
  const sample = document.createElement('canvas');
  const backdrop = sample.getContext('2d');
  let profile;
  let ready = false;

  function measureLight() {
    const count = 180;
    sample.width = width;
    sample.height = height + count;
    for (let i = 0; i < count; i++) {
      const x = i % 12 * width, y = Math.floor(i / 12) * height;
      backdrop.drawImage(frames, x + width / 2, y, 1, height, i, 0, 1, height);
      backdrop.drawImage(frames, x, y + height / 2, width, 1, 0, height + i, width, 1);
    }
    const pixels = backdrop.getImageData(0, 0, width, sample.height).data;
    return Array.from({ length: count }, (_, i) => {
      let left = 0, top = 0, lit = 0, sum = 0;
      while (left < width / 2 && pixels[((height + i) * width + left) * 4 + 3] < 128) left++;
      while (top < height / 2 && pixels[(top * width + i) * 4 + 3] < 128) top++;
      for (let y = top; y < height - top; y++) {
        if (pixels[(y * width + i) * 4 + 1] > 195) {
          lit++;
          sum += y;
        }
      }
      return { left, top, center: lit ? sum / lit : height / 2, level: unit((lit - 9) / 36) };
    });
  }

  // Cache the patch behind the capsule, matching the cover crop at each breakpoint.
  function alignBackdrop() {
    const box = surface.getBoundingClientRect();
    const lens = canvas.getBoundingClientRect();
    if (!box.width || !box.height || !lens.width || !lens.height || !surface.naturalWidth) return;
    const scale = Math.max(box.width / surface.naturalWidth, box.height / surface.naturalHeight);
    const x = lens.left - box.left + (surface.naturalWidth * scale - box.width) * 0.53;
    const y = lens.top - box.top + (surface.naturalHeight * scale - box.height) * 0.5;
    // Cache a soft, low-resolution crop. Only the background is diffused.
    sample.width = 16;
    sample.height = 7;
    backdrop.imageSmoothingQuality = 'high';
    backdrop.drawImage(surface, x / scale, y / scale, lens.width / scale, lens.height / scale,
      0, 0, sample.width, sample.height);
    ready = true;
    if (lastFrame >= 0) draw(lastFrame, true);
  }

  function refract(frame) {
    if (!ready) return;
    const { left, top, center, level } = profile[frame];
    const radius = height / 2 - top;
    if (!radius || left >= width / 2) return;
    const strength = reduced ? 0 : level * (2 - level) * unit((126 - frame) / 7);
    context.save();
    context.beginPath();
    context.roundRect(left, top, width - 2 * left, 2 * radius, radius);
    context.clip();
    if (!strength) {
      context.drawImage(sample, 0, 0, width, height);
    } else {
      for (let y = top; y < height - top; y++) {
        const dy = y - center;
        const bend = strength * Math.exp(-dy * dy / 1100) * unit((radius - Math.abs(y - height / 2)) / 13);
        const inset = sample.width * 0.065 * bend;
        const sourceY = (y - 0.12 * dy * bend) * sample.height / height;
        context.drawImage(sample, inset, sourceY, sample.width - 2 * inset, sample.height / height, 0, y, width, 1);
      }
    }
    context.restore();
  }

  function draw(frame, force = false) {
    if (!force && lastFrame === frame) return;
    lastFrame = frame;
    context.clearRect(0, 0, width, height);
    refract(frame);
    context.drawImage(frames, frame % 12 * width, Math.floor(frame / 12) * height,
      width, height, 0, 0, width, height);
  }

  const unit = value => Math.min(1, Math.max(0, value));
  function render() {
    const t = reduced ? 8200 : elapsed;
    const stage = t < 4200 ? 0 : t < 5180 ? 1 : t < 6250 ? 2 : 3;
    if (demo.dataset.stage !== String(stage)) {
      demo.dataset.stage = String(stage);
      label.textContent = ['正在聆听', '正在转写', '正在整理文字', '已填入'][stage];
      check.toggleAttribute('hidden', stage !== 3);
      hint.hidden = stage > 1;
      hint.textContent = stage === 0 ? '松开右 Option 后开始转写' : '右 Option 已松开';
      result.hidden = stage < 2;
    }
    // Reverse the closing frames into the next example instead of jumping to full width.
    const opening = unit((t - (duration - 960)) / 900);
    const frame = opening > 0 ? 179 - Math.round(53 * opening) : Math.min(179, Math.floor(t * 0.03));
    draw(reduced ? 92 : frame);
    // Keep text in the flow throughout, even at a line break.
    const spoken = Math.max(visibleLetters, 1 + unit(t / 3920) * letters.length);
    for (let i = 0; i < letters.length; i++) {
      const opacity = String(unit(spoken - i));
      if (letters[i].style.opacity !== opacity) letters[i].style.opacity = opacity;
    }
    const removed = unit((t - 5210) / 380);
    cut.style.setProperty('--cut', removed);
    cut.style.color = removed ? '#855339' : '';
    const inserted = resultVisible ? 1 : unit((t - 5680) / 540);
    result.style.opacity = inserted;
    result.style.transform = 'translateY(' + (1 - inserted) * 4 + 'px)';
    line.style.transform = 'scaleX(' + (t / duration) + ')';
    paper.style.setProperty('--text-opacity', unit((duration - t) / 260));
  }

  function tick(now) {
    request = 0;
    if (previous !== null && now - previous < 1000 / 30 - 0.5) {
      request = requestAnimationFrame(tick);
      return;
    }
    if (previous !== null) elapsed += Math.max(0, now - previous);
    previous = now;
    if (elapsed >= duration) {
      elapsed %= duration;
      example = (example + 1) % examples.length;
      showExample();
    }
    render();
    request = requestAnimationFrame(tick);
  }

  function sync() {
    if (request) cancelAnimationFrame(request);
    request = 0;
    previous = null;
    const title = reduced ? '下一个示例' : paused ? '继续演示' : '暂停演示';
    toggle.title = title;
    toggle.setAttribute('aria-label', title);
    demo.classList.toggle('paused', paused || reduced);
    replay.hidden = reduced;
    if (visible && !document.hidden && !paused && !reduced) request = requestAnimationFrame(tick);
  }

  function restart() {
    elapsed = 0;
    paused = false;
    visibleLetters = 0;
    resultVisible = false;
    render();
    sync();
  }

  async function start() {
    if (!context || !('IntersectionObserver' in window)) return;
    await frames.decode();
    if (frames.naturalWidth !== 3456 || frames.naturalHeight !== 1800) return;
    if (backdrop && context.roundRect && 'ResizeObserver' in window) {
      // If the artwork cannot be decoded, keep the original sprite player.
      surface.decode().then(() => {
        profile = measureLight();
        alignBackdrop();
        const observer = new ResizeObserver(alignBackdrop);
        observer.observe(surface);
        observer.observe(canvas);
      }).catch(() => { ready = false; });
    }
    // Use one preference for the frame, controls and playback scheduler.
    reduced = motion.matches;
    showExample();
    render();
    toggle.addEventListener('click', () => {
      if (reduced) {
        example = (example + 1) % examples.length;
        showExample();
        render();
      } else {
        paused = !paused;
        if (paused) {
          // Finish any partly visible glyph or result without advancing the timeline.
          visibleLetters = Math.ceil(1 + unit(elapsed / 3920) * letters.length);
          resultVisible = elapsed > 5680;
          render();
        }
      }
      sync();
    });
    replay.addEventListener('click', restart);
    document.addEventListener('visibilitychange', sync);
    motion.addEventListener('change', event => {
      reduced = event.matches;
      lastFrame = -1;
      render();
      sync();
    });
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting && entry.intersectionRatio >= 0.2;
      sync();
    }, { threshold: [0, 0.2] }).observe(demo);
    controls.hidden = false;
    sync();
  }

  start().catch(() => {
    // Failed image decoding leaves the original static comparison intact.
    controls.hidden = true;
  });
})();
