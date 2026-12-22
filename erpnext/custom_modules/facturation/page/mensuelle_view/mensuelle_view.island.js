import { mountVueIsland } from "@framework/ui/island";

import Page from "./mensuelle_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
