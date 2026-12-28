/** Posts to the app and gives back its answer, or an error that can be shown as it is. */
export async function post<T extends object>(path: string, body: object = {}): Promise<T | { error: string }> {
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    const answer = await response.json();
    if (response.ok || answer.error) return answer;
  } catch {
    // The server could not be reached, or it failed without saying why.
  }
  return { error: "That didn\u2019t work. Check your internet connection and try again." };
}
