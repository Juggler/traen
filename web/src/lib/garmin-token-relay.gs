// traen's Garmin token relay (traen WORKLOG D290). Paste this into a new Google Apps Script project in
// your own Google account and deploy it as a web app: Execute as "Me", Who has access "Anyone". Then
// paste the web app's URL on traen's Profile screen, under Garmin.
//
// Why: Garmin's Personal API refuses to give traen's server the day-long token it exchanges your key
// for, but still gives one to Google's servers. traen sends your key here, this asks Garmin for a token
// and hands it back. It stores nothing and logs nothing, and it only ever calls Garmin's token address.

var TOKEN_URL = "https://personal.connectapi.garmin.com/personalapitoken-service/personal-api/personal-api-key/token";
var RELAY = "traen-garmin-token-relay";

function doPost(e) {
  var key = "";
  try {
    key = String(JSON.parse(e.postData.contents).key || "");
  } catch (err) {
    return answer_({ relay: RELAY, error: "bad request" });
  }
  if (!/^[!-~]{8,4096}$/.test(key)) return answer_({ relay: RELAY, error: "bad request" });
  var response = UrlFetchApp.fetch(TOKEN_URL, {
    method: "post",
    headers: { Accept: "*/*", Authorization: "ApiKey " + key },
    muteHttpExceptions: true,
    followRedirects: false,
  });
  var status = response.getResponseCode();
  if (status !== 200) return answer_({ relay: RELAY, status: status });
  return answer_({ relay: RELAY, status: status, token: response.getContentText().trim() });
}

// Opening the web app's URL in a browser shows this: the address is right, and nothing else happens.
function doGet() {
  return answer_({ relay: RELAY });
}

function answer_(body) {
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(ContentService.MimeType.JSON);
}
