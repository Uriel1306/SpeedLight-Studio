/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type Audio = string[];
export type AudioStream = number;
export type Report = string | null;
export type SchemaVersion = number;
export type Video = string[];

/**
 * `.studio/selection.json`: which input/ files the user chose in Setup.
 */
export interface Selection {
  audio?: Audio;
  audio_stream?: AudioStream;
  report?: Report;
  schema_version?: SchemaVersion;
  video?: Video;
}
