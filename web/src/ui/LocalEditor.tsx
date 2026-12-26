// @NATIVE_MIGRATION navigation: window.location.search picks the editor version (D-97, ?edition=); native: build-time app config.
// The internal map editor on this PC's server (/api/v1: kitchens, sets, folders). Dev and local builds only: main.tsx
// loads this file behind __PRODUCTION_BUILD__, so a production build has neither it nor the local editor API (T-038).
import { createApi, type Api } from '../core/api';
import { createEditorStore, type EditorStore } from '../core/store';
import { editionFrom, featuresOf, type Edition } from '../core/edition';
import { browserHttp } from '../adapters/http';
import { EditorScreen } from './App';
import { createReviewApi, createReviewStore, reviewFrom, type ReviewStore } from '../core/review';
import ReviewScreen from './ReviewScreen';

// made on first use, so the cloud app never builds it
let local: { api: Api; store: EditorStore; edition: Edition } | null = null;
function localEditor() {
  if (!local) {
    const api = createApi(browserHttp);
    // D-97: internal (every development option) or carpenter (only the carpenter's flow)
    const edition = editionFrom(window.location.search);
    local = { api, edition, store: createEditorStore(api, undefined, { preciseFor: featuresOf(edition).preciseFor }) };
  }
  return local;
}

// T-111: the owner's map review (?review=1) on the same local server and editor store
let review: ReviewStore | null = null;

export default function LocalEditor() {
  const ed = localEditor();
  if (reviewFrom(window.location.search)) {
    review ??= createReviewStore(createReviewApi(browserHttp), ed.store);
    return <ReviewScreen api={ed.api} editor={ed.store} review={review} />;
  }
  return <EditorScreen {...ed} />;
}
