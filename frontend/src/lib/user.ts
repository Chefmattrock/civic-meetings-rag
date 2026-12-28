const STORAGE_KEY = "civic_anonymous_user_id";

export function getAnonymousUserId(): string {
  if (typeof window === "undefined") {
    return "";
  }
  let id = localStorage.getItem(STORAGE_KEY);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(STORAGE_KEY, id);
  }
  return id;
}
