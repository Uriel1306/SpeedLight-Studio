/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type Aliases = string[];
export type DuckUnderMs = number;
export type File = string;
export type GainDb = number;
export type Kind = "intro" | "beat" | "transition" | "outro" | "bumper";
export type Mode = "insert_external" | "source_segment";
export type InsertIntroAtStart = boolean;
export type Root = string;
export type SchemaVersion = number;

export interface AssetsMap {
  assets?: Assets;
  defaults?: AssetDefaults;
  root?: Root;
  schema_version?: SchemaVersion;
}
export interface Assets {
  [k: string]: Asset;
}
export interface Asset {
  aliases?: Aliases;
  duck_under_ms?: DuckUnderMs;
  file: File;
  gain_db?: GainDb;
  kind?: Kind;
  mode?: Mode;
}
export interface AssetDefaults {
  insert_intro_at_start?: InsertIntroAtStart;
}
