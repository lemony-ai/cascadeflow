import { describe, expect, it } from 'vitest';
import { estimateConfidenceFromLogprobs } from '../../streaming/utils';

describe('estimateConfidenceFromLogprobs', () => {
  it('uses the middle log probability for an odd number of tokens', () => {
    expect(estimateConfidenceFromLogprobs([-0.1, -0.5, -0.3], 'median'))
      .toBeCloseTo(Math.exp(-0.3), 12);
  });

  it('averages the middle log probabilities for an even number of tokens', () => {
    expect(estimateConfidenceFromLogprobs([-0.1, -1.5, -0.5, -0.3], 'median'))
      .toBeCloseTo(Math.exp(-0.4), 12);
  });
});
