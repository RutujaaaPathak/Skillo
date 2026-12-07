import { useState, useRef, useCallback, useEffect } from 'react';

const MAX_TAB_SWITCHES = 3;

export function useScreenIntegrity() {
  const [status, setStatus] = useState('running');
  const [error, setError] = useState(null);
  // Set when a click on "Enter fullscreen" is refused by the browser.
  const [requestError, setRequestError] = useState(null);
  const [isFullscreen, setIsFullscreen] = useState(!!document.fullscreenElement);
  const [tabSwitches, setTabSwitches] = useState(0);
  const [warnings, setWarnings] = useState([]);
  const fullscreenRef = useRef(isFullscreen);
  const tabSwitchRef = useRef(0);

  const addWarning = useCallback((msg) => {
    setWarnings(prev => [...prev.slice(-4), msg]);
  }, []);

  const fullscreenEverRef = useRef(false);

  const handleFullscreenChange = useCallback(() => {
    const fs = !!document.fullscreenElement;
    setIsFullscreen(fs);
    if (fs) {
      fullscreenEverRef.current = true;
      setRequestError(null);
      if (tabSwitchRef.current < MAX_TAB_SWITCHES) {
        setStatus('passed');
        setError(null);
      }
    }
    fullscreenRef.current = fs;
    if (!fs && fullscreenEverRef.current) {
      addWarning('Fullscreen exited');
      setStatus('failed');
      setError('Fullscreen was exited during verification');
    }
  }, [addWarning]);

  const handleVisibilityChange = useCallback(() => {
    if (document.visibilityState === 'hidden') {
      tabSwitchRef.current += 1;
      setTabSwitches(tabSwitchRef.current);
      addWarning('Tab switch detected');
      if (tabSwitchRef.current >= MAX_TAB_SWITCHES) {
        setStatus('failed');
        setError('Maximum tab switches exceeded');
      }
    }
  }, [addWarning]);

  const handleWindowBlur = useCallback(() => {
    addWarning('Window lost focus');
  }, [addWarning]);

  useEffect(() => {
    document.addEventListener('fullscreenchange', handleFullscreenChange);
    document.addEventListener('webkitfullscreenchange', handleFullscreenChange);
    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('blur', handleWindowBlur);

    const interval = setInterval(() => {
      if (!fullscreenRef.current && fullscreenEverRef.current) {
        setStatus('failed');
        setError('Fullscreen required for exam');
      }
    }, 5000);

    return () => {
      document.removeEventListener('fullscreenchange', handleFullscreenChange);
      document.removeEventListener('webkitfullscreenchange', handleFullscreenChange);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('blur', handleWindowBlur);
      clearInterval(interval);
    };
  }, [handleFullscreenChange, handleVisibilityChange, handleWindowBlur]);

  // `quiet` is for the automatic attempt on page load, which browsers
  // refuse without a click; only a refused click is shown to the student.
  const requestFullscreen = useCallback(async (quiet = false) => {
    const el = document.documentElement;
    const refused = () => {
      if (quiet !== true) setRequestError('Your browser did not allow fullscreen. Open the exam in a normal browser tab (not an embedded or app window) and try again.');
    };
    try {
      if (el.requestFullscreen) {
        await el.requestFullscreen();
      } else if (el.webkitRequestFullscreen) {
        await el.webkitRequestFullscreen();
      } else {
        refused();
        return;
      }
      // Some browsers resolve without entering fullscreen.
      if (!document.fullscreenElement && !document.webkitFullscreenElement) refused();
    } catch (err) {
      if (err.name !== 'TypeError') addWarning('Fullscreen request failed');
      refused();
    }
  }, [addWarning]);

  const reset = useCallback(() => {
    setStatus('running');
    setError(null);
    setTabSwitches(0);
    setWarnings([]);
    tabSwitchRef.current = 0;
    requestFullscreen();
  }, [requestFullscreen]);

  useEffect(() => {
    if (status === 'running' && isFullscreen && tabSwitches < MAX_TAB_SWITCHES) {
      setStatus('passed');
    }
  }, [isFullscreen, tabSwitches, status]);

  return { status, error, requestError, isFullscreen, tabSwitches, warnings, requestFullscreen, reset };
}
