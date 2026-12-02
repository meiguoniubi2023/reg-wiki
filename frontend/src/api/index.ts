import { systemApi } from './system'
import { rawApi } from './raw'
import { wikiApi } from './wiki'
import { queryApi } from './query'
import { auditApi } from './audit'

export * from '../types/domain'
export { systemApi, rawApi, wikiApi, queryApi, auditApi }

/** Unified facade for convenient imports across views */
export const api = {
  ...systemApi,
  ...rawApi,
  ...wikiApi,
  ...queryApi,
  ...auditApi,
}
