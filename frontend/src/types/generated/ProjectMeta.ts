/* GENERATED from backend/schemas by scripts/gen-types.mjs. DO NOT EDIT. */

export type AllowCloud = boolean;
export type CreatedAt = string;
export type DisplayName = string;
export type ProjectId = string;
export type SchemaVersion = number;
export type SelectedShortExampleIds = string[] | null;
export type WorkspaceId = string | null;

/**
 * Immutable identity + the one persistent privacy flag. `allow_cloud` lives ONLY here.
 */
export interface ProjectMeta {
  allow_cloud: AllowCloud;
  created_at: CreatedAt;
  display_name: DisplayName;
  project_id: ProjectId;
  schema_version: SchemaVersion;
  selected_short_example_ids: SelectedShortExampleIds;
  workspace_id: WorkspaceId;
}
