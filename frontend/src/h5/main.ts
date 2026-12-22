import { createApp, h } from 'vue'
import { RouterView } from 'vue-router'
import Vant from 'vant'
import 'vant/lib/index.css'

import router from './router'
import './style.css'

const app = createApp({
  name: 'H5App',
  render: () => h(RouterView),
})

app.use(router)
app.use(Vant)
app.mount('#app')
