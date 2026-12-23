import { mountVueIsland } from "@framework/ui/island";

import Page from "./declaration_mensuelle.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
