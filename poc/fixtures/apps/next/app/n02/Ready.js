'use client';
import { useEffect } from 'react';

export default function Ready() {
  useEffect(() => { window.__p0WhenLoaded().then(window.__p0MarkReady); }, []);
  return null;
}
