/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type AudioSec = number | null;
export type ComputeType = string;
export type Language = string;
export type Model = string;
export type SchemaVersion = number;
export type End = number;
export type Id = string;
export type Speaker = string | null;
export type Start = number;
export type Text = string;
export type W0 = number;
export type W1 = number;
export type Sentences = Sentence[];
export type End1 = number;
export type Id1 = number;
export type Prob = number | null;
export type Speaker1 = string | null;
export type Start1 = number;
export type Text1 = string;
export type Words = Word[];

export interface Transcript {
  audio_sec: AudioSec;
  compute_type: ComputeType;
  language: Language;
  model: Model;
  schema_version: SchemaVersion;
  sentences: Sentences;
  words: Words;
}
export interface Sentence {
  end: End;
  id: Id;
  speaker: Speaker;
  start: Start;
  text: Text;
  w0: W0;
  w1: W1;
}
export interface Word {
  end: End1;
  id: Id1;
  prob: Prob;
  speaker: Speaker1;
  start: Start1;
  text: Text1;
}
