import { expect, it } from 'vitest';
import { getBuiltinDomainConfig } from '../config/domain-config';
import { Domain } from '../routers/domain-router';

it.each([Domain.CREATIVE, Domain.GENERAL, Domain.CONVERSATION, Domain.SUMMARY])(
  'uses Haiku 4.5 as the built-in drafter for %s',
  (domain) => {
    expect(getBuiltinDomainConfig(domain)?.drafter).toBe('claude-haiku-4-5-20251001');
  }
);
