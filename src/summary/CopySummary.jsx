import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { reportText } from './report';

export default function CopySummary({ report }) {
  const [state, setState] = useState('idle');
  async function copy() {
    try {
      await navigator.clipboard.writeText(reportText(report));
      setState('copied');
      setTimeout(() => setState('idle'), 2000);
    } catch {
      setState('failed');
    }
  }
  const label = { idle: 'Copy summary', copied: 'Copied', failed: 'Copy failed' }[state];
  return <Button variant="outline" onClick={copy} aria-live="polite">
    {state === 'copied' ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}{label}
  </Button>;
}