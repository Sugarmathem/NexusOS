'use client';

import { useEffect, useRef } from 'react';
import './PixelCard.css';

const VARIANTS = {
  default: { gap: 5, speed: 35, colors: '#f8fafc,#f1f5f9,#cbd5e1' },
  blue: { gap: 10, speed: 25, colors: '#e0f2fe,#7dd3fc,#0ea5e9' },
  yellow: { gap: 3, speed: 20, colors: '#fef08a,#fde047,#eab308' },
  pink: { gap: 6, speed: 80, colors: '#fecdd3,#fda4af,#e11d48' },
};

class Pixel {
  constructor(x, y, color, speed, delay) {
    this.x = x;
    this.y = y;
    this.color = color;
    this.speed = Math.random() * 0.5 * speed + 0.1;
    this.delay = delay;
    this.wait = 0;
    this.size = 0;
    this.maxSize = Math.random() * 1.5 + 0.5;
  }

  draw(context) {
    context.fillStyle = this.color;
    context.fillRect(this.x, this.y, this.size, this.size);
  }
}

export default function PixelCard({
  variant = 'default',
  gap,
  speed,
  colors,
  noFocus = false,
  className = '',
  style,
  children,
}) {
  const containerRef = useRef(null);
  const canvasRef = useRef(null);
  const pixelsRef = useRef([]);
  const animationRef = useRef(0);
  const activeRef = useRef(false);
  const config = VARIANTS[variant] ?? VARIANTS.default;
  const pixelGap = gap ?? config.gap;
  const pixelSpeed = speed ?? config.speed;
  const palette = colors ?? config.colors;

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    const context = canvas?.getContext('2d');
    if (!container || !canvas || !context) return undefined;

    let width = 0;
    let height = 0;
    const resize = () => {
      const rect = container.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      width = Math.floor(rect.width);
      height = Math.floor(rect.height);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      const paletteColors = palette.split(',');
      const centerX = width / 2;
      const centerY = height / 2;
      pixelsRef.current = [];

      for (let x = 0; x < width; x += Math.max(1, Number.parseInt(pixelGap, 10))) {
        for (let y = 0; y < height; y += Math.max(1, Number.parseInt(pixelGap, 10))) {
          const distance = Math.hypot(x - centerX, y - centerY);
          pixelsRef.current.push(new Pixel(
            x,
            y,
            paletteColors[Math.floor(Math.random() * paletteColors.length)],
            pixelSpeed / 100,
            distance,
          ));
        }
      }
    };

    const observer = new ResizeObserver(resize);
    observer.observe(container);
    resize();

    const animate = (appearing) => {
      activeRef.current = appearing;
      cancelAnimationFrame(animationRef.current);
      let previous = performance.now();

      const frame = (now) => {
        const delta = Math.min((now - previous) / 16.67, 2);
        previous = now;
        context.clearRect(0, 0, width, height);
        let stillActive = appearing;

        for (const pixel of pixelsRef.current) {
          if (appearing) {
            if (pixel.wait < pixel.delay) {
              pixel.wait += delta * 8;
            } else {
              pixel.size = Math.min(pixel.maxSize, pixel.size + pixel.speed * delta);
            }
          } else {
            pixel.size = Math.max(0, pixel.size - 0.15 * delta);
            if (pixel.size > 0) stillActive = true;
          }
          if (pixel.size > 0) pixel.draw(context);
        }

        if (stillActive) animationRef.current = requestAnimationFrame(frame);
      };

      animationRef.current = requestAnimationFrame(frame);
    };

    const enter = () => animate(true);
    const leave = () => animate(false);
    container.addEventListener('pointerenter', enter);
    container.addEventListener('pointerleave', leave);

    return () => {
      observer.disconnect();
      container.removeEventListener('pointerenter', enter);
      container.removeEventListener('pointerleave', leave);
      cancelAnimationFrame(animationRef.current);
    };
  }, [palette, pixelGap, pixelSpeed]);

  return (
    <div
      ref={containerRef}
      className={`pixel-card ${className}`.trim()}
      style={style}
      tabIndex={noFocus ? -1 : 0}
      onFocus={() => {
        if (!noFocus) containerRef.current?.dispatchEvent(new PointerEvent('pointerenter'));
      }}
      onBlur={() => {
        if (!noFocus) containerRef.current?.dispatchEvent(new PointerEvent('pointerleave'));
      }}
    >
      <canvas ref={canvasRef} className="pixel-canvas" aria-hidden="true" />
      {children}
    </div>
  );
}
