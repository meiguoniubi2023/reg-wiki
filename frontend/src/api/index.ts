import { systemApi } from './system'
import { rawApi } from './raw'
import { wikiApi } from './wiki'
import { queryApi } from './query'

export * from '../types/domain'
export { systemApi, rawApi, wikiApi, queryApi }

/** Unified facade for convenient imports across views */
export const api = {
  ...systemApi,
  ...rawApi,
  ...wikiApi,
  ...queryApi,
}
