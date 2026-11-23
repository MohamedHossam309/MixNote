/**
 * MixNote – Real-time Job Progress Hook
 * Combines WebSocket streaming with automatic reconnection and REST polling fallback.
 */

import { useEffect, useRef, useState, useCallback } from 'react';
import { api } from '../api/client';
import type { JobProgressEvent, TranscriptionJobDetail } from '../api/types';

export interface UseJobProgressReturn {
  progress: JobProgressEvent | null;
  connectionMode: 'websocket' | 'polling' | 'disconnected';
  jobDetail: TranscriptionJobDetail | null;
  refreshJob: () => Promise<void>;
  error: string | null;
}

export function useJobProgress(jobId: string | null | undefined): UseJobProgressReturn {
  const [progress, setProgress] = useState<JobProgressEvent | null>(null);
  const [jobDetail, setJobDetail] = useState<TranscriptionJobDetail | null>(null);
  const [connectionMode, setConnectionMode] = useState<'websocket' | 'polling' | 'disconnected'>('disconnected');
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<number | null>(null);
  const pollingIntervalRef = useRef<number | null>(null);
  const isMountedRef = useRef(true);

  // Fetch full details via REST
  const fetchJobDetail = useCallback(async () => {
    if (!jobId) return;
    try {
      const data = await api.getTranscriptionJob(jobId);
      if (!isMountedRef.current) return;
      setJobDetail(data);
      setProgress({
        job_id: data.id,
        status: data.status,
        current_stage: data.current_stage,
        progress_percentage: data.progress_percentage,
        total_chunks: data.total_chunks,
        completed_chunks: data.completed_chunks,
        error_message: data.error_message,
      });
      setError(null);
    } catch (err: any) {
      if (!isMountedRef.current) return;
      setError(err?.message || 'Failed to fetch job details');
    }
  }, [jobId]);

  // Start REST polling fallback
  const startPolling = useCallback(() => {
    if (pollingIntervalRef.current) return;
    setConnectionMode('polling');
    pollingIntervalRef.current = window.setInterval(async () => {
      await fetchJobDetail();
    }, 3000);
  }, [fetchJobDetail]);

  const stopPolling = useCallback(() => {
    if (pollingIntervalRef.current) {
      clearInterval(pollingIntervalRef.current);
      pollingIntervalRef.current = null;
    }
  }, []);

  // WebSocket connection logic
  useEffect(() => {
    isMountedRef.current = true;
    if (!jobId) {
      setProgress(null);
      setJobDetail(null);
      setConnectionMode('disconnected');
      return;
    }

    // Initial REST fetch
    fetchJobDetail();

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    // Connect through proxy or direct
    const host = window.location.host;
    const wsUrl = `${protocol}//${host}/api/v1/ws/transcriptions/${jobId}`;

    let socket: WebSocket | null = null;
    let keepAliveInterval: number | null = null;

    function connectWs() {
      try {
        socket = new WebSocket(wsUrl);
        wsRef.current = socket;

        socket.onopen = () => {
          if (!isMountedRef.current) return;
          setConnectionMode('websocket');
          stopPolling();

          // Send keep-alive ping every 15s
          keepAliveInterval = window.setInterval(() => {
            if (socket && socket.readyState === WebSocket.OPEN) {
              socket.send('ping');
            }
          }, 15000);
        };

        socket.onmessage = (event) => {
          if (!isMountedRef.current) return;
          if (event.data === 'pong') return;
          try {
            const data: JobProgressEvent = JSON.parse(event.data);
            setProgress(data);

            // If job completed or failed, refresh full job details to get chunks and transcript
            if (data.status === 'completed' || data.status === 'failed' || data.status === 'cancelled') {
              fetchJobDetail();
            }
          } catch (e) {
            console.error('Failed to parse WebSocket message:', e);
          }
        };

        socket.onerror = (err) => {
          console.warn('WebSocket error, falling back to polling:', err);
          if (!isMountedRef.current) return;
          startPolling();
        };

        socket.onclose = () => {
          if (!isMountedRef.current) return;
          if (keepAliveInterval) clearInterval(keepAliveInterval);

          // If job is still in progress, start polling and try reconnecting WS in 5 seconds
          startPolling();
          reconnectTimeoutRef.current = window.setTimeout(() => {
            if (isMountedRef.current) {
              connectWs();
            }
          }, 5000);
        };
      } catch (e) {
        console.warn('Could not establish WebSocket, using polling fallback');
        startPolling();
      }
    }

    connectWs();

    return () => {
      isMountedRef.current = false;
      if (keepAliveInterval) clearInterval(keepAliveInterval);
      if (reconnectTimeoutRef.current) clearTimeout(reconnectTimeoutRef.current);
      stopPolling();
      if (socket) {
        socket.close();
      }
    };
  }, [jobId, fetchJobDetail, startPolling, stopPolling]);

  return {
    progress,
    connectionMode,
    jobDetail,
    refreshJob: fetchJobDetail,
    error,
  };
}
