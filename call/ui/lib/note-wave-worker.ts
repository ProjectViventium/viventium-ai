import { analyse } from './note-wave-signal';

// Pitch analysis can take longer than a frame. The player never waits for it.
self.onmessage = ({ data }: MessageEvent<Float32Array>) => self.postMessage(analyse(data));
