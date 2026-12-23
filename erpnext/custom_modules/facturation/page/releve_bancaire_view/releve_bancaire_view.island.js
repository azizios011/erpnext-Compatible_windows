import { mountVueIsland } from "@framework/ui/island";

import Page from "./releve_bancaire_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
