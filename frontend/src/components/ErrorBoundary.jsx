import React from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

// What browsers say when a page's file cannot be loaded, usually because a new
// deploy replaced it while this tab was open.
const MISSING_FILE =
  /dynamically imported module|importing a module script failed|unable to preload/i;

/** Shows a way out instead of a blank screen when a page fails to render. */
export default class ErrorBoundary extends React.Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const updated = MISSING_FILE.test(error.message);
    return (
      <Alert variant="destructive" className="m-4 max-w-lg">
        <AlertTitle>
          {updated ? "The app was updated" : "Something went wrong"}
        </AlertTitle>
        <AlertDescription className="space-y-3">
          <p>
            {updated
              ? "Reload the page to get the new version."
              : "This page could not be shown. Reloading may fix it."}
          </p>
          <Button variant="outline" size="sm" onClick={() => window.location.reload()}>
            Reload
          </Button>
        </AlertDescription>
      </Alert>
    );
  }
}
