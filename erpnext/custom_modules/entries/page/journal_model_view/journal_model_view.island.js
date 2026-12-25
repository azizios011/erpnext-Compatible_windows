import { mountVueIsland } from "@framework/ui/island";

import Page from "./journal_model_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
