// The last device test on this device, kept in this browser only.
const keyFor = (userId) => `device_test_${userId}`;

export function loadDeviceTest(userId) {
  try {
    const saved = JSON.parse(localStorage.getItem(keyFor(userId)));
    return saved?.at ? saved : null;
  } catch { return null; }
}

export function saveDeviceTest(userId, ready, problems) {
  try {
    localStorage.setItem(keyFor(userId), JSON.stringify({ at: new Date().toISOString(), ready, problems }));
  } catch { /* storage full or blocked: the test still works */ }
}
