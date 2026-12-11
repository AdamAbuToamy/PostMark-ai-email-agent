import { randomID } from '../deployment.ts'
// A fresh token per browser document; private chat text never enters browser storage.
const session = randomID()
export const chatSessionHeaders = () => ({ 'X-Postmark-Chat-Session': session })
