// Alternate HTTPS entry to the same Worker and the same quota.
export default {
  fetch(request, env) {
    return env.AI_WORKER.fetch(request)
  }
}
