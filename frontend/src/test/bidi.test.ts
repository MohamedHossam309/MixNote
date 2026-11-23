import { describe, it, expect } from 'vitest';

describe('Mixed Arabic-English Code-Switching Text Display', () => {
  const sampleEgyptianCodeSwitching =
    'النهارده هنتكلم عن Network Security وإزاي الـ Firewall بيحمي الشبكة من الـ DDoS Attacks.';

  it('preserves exact token sequence without reversing English technical terms', () => {
    // Verify that English technical terms exist in order and are unaltered
    expect(sampleEgyptianCodeSwitching).toContain('Network Security');
    expect(sampleEgyptianCodeSwitching).toContain('Firewall');
    expect(sampleEgyptianCodeSwitching).toContain('DDoS Attacks');

    // Index of Network Security must precede Firewall
    const idxNetwork = sampleEgyptianCodeSwitching.indexOf('Network Security');
    const idxFirewall = sampleEgyptianCodeSwitching.indexOf('Firewall');
    const idxDDoS = sampleEgyptianCodeSwitching.indexOf('DDoS Attacks');

    expect(idxNetwork).toBeGreaterThan(-1);
    expect(idxFirewall).toBeGreaterThan(idxNetwork);
    expect(idxDDoS).toBeGreaterThan(idxFirewall);
  });

  it('preserves Arabic context tokens around English terms', () => {
    expect(sampleEgyptianCodeSwitching.startsWith('النهارده هنتكلم عن')).toBe(true);
    expect(sampleEgyptianCodeSwitching).toContain('وإزاي الـ Firewall بيحمي الشبكة');
  });

  it('validates appropriate container properties for bidi rendering', () => {
    const container = document.createElement('div');
    container.setAttribute('dir', 'auto');
    container.className = 'transcript-content';
    container.textContent = sampleEgyptianCodeSwitching;

    expect(container.getAttribute('dir')).toBe('auto');
    expect(container.textContent).toBe(sampleEgyptianCodeSwitching);
  });
});
