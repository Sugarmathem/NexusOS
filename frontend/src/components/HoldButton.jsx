'use client';

import { useEffect, useRef, useState } from 'react';
import './HoldButton.css';

/**
 * @param {{
 *   children?: import('react').ReactNode,
 *   doneLabel?: import('react').ReactNode,
 *   icon?: import('react').ReactNode,
 *   doneIcon?: import('react').ReactNode,
 *   backgroundColor?: string,
 *   fillColor?: string,
 *   textColor?: string,
 *   fillTextColor?: string,
 *   size?: 'sm' | 'md' | 'lg',
 *   radius?: number,
 *   holdTime?: number,
 *   releaseTime?: number,
 *   pressScale?: number,
 *   wave?: boolean,
 *   waveAmplitude?: number,
 *   glow?: boolean,
 *   resetAfter?: number,
 *   disabled?: boolean,
 *   onHold?: () => void,
 *   onTap?: () => void,
 *   className?: string,
 * }} props
 */
export default function HoldButton({
  children = 'Hold to confirm',
  doneLabel = 'Confirmed',
  icon = null,
  doneIcon = null,
  backgroundColor = '#14532d',
  fillColor = '#16a34a',
  textColor = '#f5f5f5',
  fillTextColor = '#ffffff',
  size = 'md',
  radius = 14,
  holdTime = 2000,
  releaseTime = 200,
  pressScale = 0.97,
  wave = true,
  waveAmplitude = 6,
  glow = true,
  resetAfter = 1200,
  disabled = false,
  onHold = undefined,
  onTap = undefined,
  className = '',
}) {
  const buttonRef = useRef(null);
  const phaseRef = useRef('idle');
  const startedAtRef = useRef(0);
  const frameRef = useRef(0);
  const resetTimerRef = useRef(0);
  const pointerIdRef = useRef(null);
  const onHoldRef = useRef(onHold);
  const onTapRef = useRef(onTap);
  const [phase, setPhase] = useState('idle');

  useEffect(() => {
    onHoldRef.current = onHold;
    onTapRef.current = onTap;
  }, [onHold, onTap]);

  const updatePhase = (nextPhase) => {
    phaseRef.current = nextPhase;
    setPhase(nextPhase);
  };

  const reset = () => {
    cancelAnimationFrame(frameRef.current);
    frameRef.current = 0;
    if (buttonRef.current) buttonRef.current.style.setProperty('--hb-p', '0');
    updatePhase('idle');
  };

  const finish = () => {
    if (phaseRef.current !== 'holding') return;
    cancelAnimationFrame(frameRef.current);
    frameRef.current = 0;
    if (buttonRef.current) buttonRef.current.style.setProperty('--hb-p', '1');
    updatePhase('done');
    onHoldRef.current?.();
    if (resetAfter > 0) resetTimerRef.current = window.setTimeout(reset, resetAfter);
  };

  const begin = (input) => {
    if (disabled || phaseRef.current !== 'idle') return false;
    clearTimeout(resetTimerRef.current);
    startedAtRef.current = performance.now();
    updatePhase('holding');
    const step = (now) => {
      const progress = Math.min(1, (now - startedAtRef.current) / Math.max(1, holdTime));
      buttonRef.current?.style.setProperty('--hb-p', String(progress));
      if (progress >= 1) {
        finish();
      } else {
        frameRef.current = requestAnimationFrame(step);
      }
    };
    frameRef.current = requestAnimationFrame(step);
    return input;
  };

  const release = (cancelled = false) => {
    if (phaseRef.current !== 'holding') return;
    const heldFor = performance.now() - startedAtRef.current;
    cancelAnimationFrame(frameRef.current);
    frameRef.current = 0;
    if (buttonRef.current) {
      buttonRef.current.style.transitionDuration = `${releaseTime}ms`;
      buttonRef.current.style.setProperty('--hb-p', '0');
      window.setTimeout(() => {
        if (buttonRef.current) buttonRef.current.style.transitionDuration = '';
      }, releaseTime);
    }
    updatePhase('idle');
    if (!cancelled && heldFor < 250) onTapRef.current?.();
  };

  useEffect(() => () => {
    cancelAnimationFrame(frameRef.current);
    clearTimeout(resetTimerRef.current);
  }, []);

  const startPointer = (event) => {
    if (event.button !== 0 || !event.isPrimary || pointerIdRef.current !== null) return;
    if (!begin('pointer')) return;
    pointerIdRef.current = event.pointerId;
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const endPointer = (event, cancelled = false) => {
    if (event.pointerId !== pointerIdRef.current) return;
    pointerIdRef.current = null;
    release(cancelled);
  };

  const progress = phase === 'done' ? doneLabel : children;

  return (
    <button
      ref={buttonRef}
      type="button"
      disabled={disabled}
      className={`hold-button hold-button--${size} ${className}`.trim()}
      data-phase={phase}
      data-glow={glow ? 'true' : undefined}
      style={{
        '--hb-radius': `${radius}px`,
        '--hb-bg': backgroundColor,
        '--hb-fill': fillColor,
        '--hb-text': textColor,
        '--hb-fill-text': fillTextColor,
        '--hb-press': pressScale,
        '--hb-wave': `${wave ? waveAmplitude : 0}px`,
      }}
      onPointerDown={startPointer}
      onPointerUp={(event) => endPointer(event)}
      onPointerCancel={(event) => endPointer(event, true)}
      onPointerLeave={() => { if (pointerIdRef.current !== null) release(true); }}
      onKeyDown={(event) => {
        if ((event.key === ' ' || event.key === 'Enter') && !event.repeat) {
          event.preventDefault();
          begin('key');
        }
        if (event.key === 'Escape' && phaseRef.current === 'holding') release(true);
      }}
      onKeyUp={(event) => {
        if ((event.key === ' ' || event.key === 'Enter') && phaseRef.current === 'holding') {
          event.preventDefault();
          release();
        }
      }}
      onBlur={() => { if (phaseRef.current === 'holding') release(true); }}
      onContextMenu={(event) => event.preventDefault()}
      aria-busy={phase === 'holding'}
    >
      <span className="hold-button__fill" aria-hidden="true" />
      <span className="hold-button__label">
        {phase === 'done' ? doneIcon : icon}
        {progress}
      </span>
      <span className="hold-button__sr">Press and hold for {Math.round(holdTime / 100) / 10} seconds to confirm</span>
    </button>
  );
}
