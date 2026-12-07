import { useState } from 'react';
import Icon from './Icon.jsx';

// Copies a class code and says so. Browsers only allow copying on a secure
// page, so when it fails the button asks the person to copy it by hand.
export default function CopyCode({ code, label = 'Copy code', className = '' }) {
  const [result, setResult] = useState('');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setResult('Copied');
    } catch {
      setResult('Copy it by hand');
    }
    setTimeout(() => setResult(''), 2000);
  };
  return (
    <button type="button" onClick={copy} className={`inline-flex items-center justify-center gap-xs ${className}`}>
      <Icon name={result === 'Copied' ? 'check' : 'content_copy'} className="text-sm" />
      <span aria-live="polite">{result || label}</span>
    </button>
  );
}
