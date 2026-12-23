import json
import re
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from playwright.sync_api import expect

from airlock.business_logic import bll
from airlock.enums import RequestFileType, RequestStatus, Visibility
from airlock.types import UrlPath
from tests import factories

from .conftest import click_and_htmx, login_as_user, wait_for_table_load
from .utils import screenshot_element_with_padding, take_screenshot


@pytest.fixture(autouse=True)
def hide_nav_item_switch_user(settings):
    # The switch-user nav item is rendered when settings.DEV_USERS is truthy.
    # Override via settings (rather than patching airlock.nav.dev_users) because
    # Django caches the resolved context-processor function; patching the module
    # attribute after that cache is populated has no effect, and patching it before
    # populates the cache with the mock, affecting other tests.
    # This worked (possibly just by luck) when the tests were run serially, but
    # causes failures when they'rerun in parallel
    settings.DEV_USERS = {}


def get_user_data():
    author_username = "researcher"
    author_workspaces = {
        "my-workspace": {
            "project_details": {
                "name": "My Project",
                "ongoing": True,
                "orgs": ["My Organisation"],
            },
            "archived": False,
        }
    }
    user_dicts = {
        "author": factories.create_api_user(
            fullname="Author",
            username=author_username,
            workspaces=author_workspaces,
            output_checker=False,
        ),
        "checker1": factories.create_api_user(
            fullname="Output Checker 1",
            username="checker1",
            workspaces=[],
            output_checker=True,
        ),
        "checker2": factories.create_api_user(
            fullname="Output Checker 2",
            username="checker2",
            workspaces=[],
            output_checker=True,
        ),
        "copilot": factories.create_api_user(
            fullname="Copilot",
            username="copilot",
            workspaces=[],
            copiloted_workspaces=["workspace-1"],
            output_checker=False,
        ),
    }

    author = factories.create_airlock_user(
        username=author_username,
        workspaces=author_workspaces,
        output_checker=False,
    )

    return author, user_dicts


def move_mouse_from(page):
    """
    Move the mouse away from any elements it might be hovering over so that we
    don't screenshot tooltips.
    """
    # Note there's a locator.dispatch_event('mouseleave') method, which does move the
    # pointer off the button, but it doesn't get rid of the tooltip until you move the
    # mouse again. Moving it to 0, 0 ensures that it doesn't accidentally land on some
    # other element that has a tooltip
    page.mouse.move(0, 0)


def test_screenshot_from_creation_to_release(
    page, live_server, context, upload_files_stubber
):
    author, user_dicts = get_user_data()

    # set up a workspace with files in a subdirectory
    workspace = factories.create_workspace("my-workspace")

    factories.write_workspace_file(
        workspace,
        "outputs/file1.csv",
        "Age Band,Mean\n0-20,10\n21-40,20\n41-60,30\n60+,40",
    )
    factories.write_workspace_file(
        workspace,
        "outputs/file2.csv",
        "Variable 1,Variable 2\nA,1\nB,2\nC,3\nD,4",
    )
    factories.write_workspace_file(
        workspace,
        "outputs/summary.txt",
        "A summary of the data for output.",
    )

    factories.write_workspace_file(
        workspace,
        "outputs/supporting.txt",
        "The supporting content",
    )
    factories.write_workspace_file(
        workspace,
        "metadata/action_name.log",
        "This is a line of log output\n" * 1000,
    )

    # Log in as a researcher
    login_as_user(live_server, context, user_dicts["author"])
    page.goto(live_server.url)

    # workspaces index page
    take_screenshot(page, "workspaces_index.png")

    # workspace view page
    page.goto(live_server.url + workspace.get_url())
    take_screenshot(page, "workspace_view.png")

    page.goto(live_server.url + workspace.get_url(UrlPath("metadata/action_name.log")))
    wait_for_table_load(page)
    take_screenshot(page, "workspace_view_metadata.png")

    # Directory view
    page.goto(live_server.url + workspace.get_url(UrlPath("outputs")))
    wait_for_table_load(page)
    take_screenshot(page, "workspace_directory_view.png")
    # Content only in directory view
    content = page.locator("#selected-contents")
    take_screenshot(content, "workspace_directory_content.png")

    # File view page
    page.goto(live_server.url + workspace.get_url(UrlPath("outputs/file1.csv")))
    wait_for_table_load(page)
    take_screenshot(page, "workspace_file_view.png")

    # CSV summary
    iframe_content = page.locator("#content-iframe").content_frame
    csv_summary_container = iframe_content.get_by_test_id("csv-summary")
    csv_summary_toggle = csv_summary_container.get_by_text("View summary stats")

    expect(csv_summary_toggle).to_be_visible()
    screenshot_element_with_padding(
        page,
        csv_summary_toggle,
        "csv_summary_toggle.png",
        extra={"y": -60, "height": 130, "x": -50, "width": -100},
    )

    # Open CSV summary and screenshot
    csv_summary_toggle.click()
    take_screenshot(csv_summary_container, "csv_summary_open.png")
    # Open Notes and screenshot
    notes_btn = csv_summary_container.get_by_text("Notes")
    notes_btn.click()
    # find last note and scroll into view
    csv_summary_container.get_by_text(
        "calculated as divisible by N if"
    ).scroll_into_view_if_needed()
    # Screenshot notes with some extra vcontent above to show it's expanded under the table
    screenshot_element_with_padding(
        page,
        csv_summary_container.get_by_test_id("csv-summary-notes"),
        "csv_summary_notes.png",
        extra={"y": -50, "height": 50},
    )
    # Close csv summary
    csv_summary_toggle.click()

    # More dropdown
    more_locator = page.locator("#file-button-more")
    more_locator.click()
    # Screenshot both the full page and the element; these will be used in different
    # places in the docs
    take_screenshot(page, "more_dropdown.png")
    screenshot_element_with_padding(
        page,
        more_locator,
        "more_dropdown_el.png",
        extra={"x": -180, "width": 180, "height": 120},
    )
    # Close the more dropdown and unfocus
    page.keyboard.press("Escape")
    more_locator.blur()

    # Add file button
    add_file_button = page.locator("button[value=add_files]")
    take_screenshot(content, "add_file_button.png")
    screenshot_element_with_padding(
        page, content, "add_file_button.png", crop={"height": 0.5}
    )

    # Click to add file and fill in the form with a new group name
    add_file_button.click()
    page.locator("#id_new_filegroup").fill("my-group")
    form_element = page.get_by_role("form")
    screenshot_element_with_padding(page, form_element, "add_file_modal.png")

    # create the release request outside of the browser so we can use its methods
    # and avoid clicking through all the files to add them
    release_request = factories.create_request_at_status(
        workspace,
        RequestStatus.PENDING,
        author,
    )

    # Add files separately so we have an incomplete group
    factories.add_request_file(release_request, "my-group", path="outputs/file1.csv")
    factories.add_request_file(release_request, "my-group", path="outputs/file2.csv")
    factories.add_request_file(release_request, "my-group", path="outputs/summary.txt")
    factories.add_request_file(
        release_request,
        "my-group",
        path="outputs/supporting.txt",
        filetype=RequestFileType.SUPPORTING,
    )

    # Go to the overview page to screenshot the incomplete filegroup warning
    page.goto(live_server.url + release_request.get_url())
    take_screenshot(page, "request_overview_incomplete_filegroup.png")

    page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
    # screenshot the tree
    take_screenshot(page.locator("#tree"), "request_tree.png")

    context_input = page.locator("#id_context")
    context_input.fill("These files describe data by age band.")

    controls_input = page.locator("#id_controls")
    controls_input.fill("Small numbers have been suppressed.")

    # Add context & controls to the filegroup
    take_screenshot(page, "context_and_controls.png")

    # Save
    page.locator("#edit-group-button").click()

    # Add a comment for the later screeenshots
    bll.group_comment_create(
        release_request,
        group="my-group",
        comment="Please review my release request",
        visibility=Visibility.PUBLIC,
        user=author,
    )

    page.goto(live_server.url + release_request.get_url("my-group"))
    take_screenshot(page, "withdraw_all_files_from_group.png")

    # Submit request
    page.goto(live_server.url + release_request.get_url())
    page.locator("button[data-modal=submitRequest]").click()
    take_screenshot(page, "submit_request.png")
    page.locator("#submit-for-review-button").click()
    take_screenshot(page, "submitted_request.png")

    def do_review(screenshot=True):
        # Approve file1.csv
        page.goto(
            live_server.url
            + release_request.get_url(UrlPath("my-group/outputs/file1.csv"))
        )
        wait_for_table_load(page)

        if screenshot:
            # Screenshot the request file page before voting
            take_screenshot(page, "file_review.png")

        page.locator("#file-approve-button").click()

        if screenshot:
            # More dropdown (includes download file option)
            more_locator = page.locator("#file-button-more")
            more_locator.click()
            screenshot_element_with_padding(
                page,
                more_locator,
                "more_dropdown_el_request_file.png",
                extra={"x": -180, "width": 180, "height": 160},
            )
            # Close the more dropdown and unfocus
            page.keyboard.press("Escape")
            more_locator.blur()

            # screenshot the modal button
            modal_button = page.locator("button[data-modal=group-context]")
            take_screenshot(modal_button, "view_context_and_comments_button.png")

            # Click to open the context modal
            modal_button.click()
            take_screenshot(page, "context_modal.png")

            page.get_by_role("button", name="Close").first.click()

        if screenshot:
            # Screenshot the request file page after voting
            take_screenshot(page, "file_approved.png")

        # Request changes on file2.csv
        page.goto(
            live_server.url
            + release_request.get_url(UrlPath("my-group/outputs/file2.csv"))
        )

        page.locator("#file-request-changes-button").click()
        # Request changes on summary.txt
        page.goto(
            live_server.url
            + release_request.get_url(UrlPath("my-group/outputs/summary.txt"))
        )
        page.locator("#file-request-changes-button").click()

        if screenshot:
            # take a screenshot of the action required alert
            move_mouse_from(page)
            take_screenshot(page, "comments_required_before_submitting_review.png")

            # Make a comment on the file
            page.locator("button[data-modal=group-context]").click()
            group_comment_locator = page.locator("#selected-contents").get_by_role(
                "form", name="group-comment-form"
            )
            comment_locator = group_comment_locator.get_by_role(
                "textbox", name="comment"
            )
            comment_locator.fill("Please update with more descriptive variable names")
            comment_button = group_comment_locator.get_by_role("button", name="Comment")
            comment_button.scroll_into_view_if_needed()

            # screenshot with extra space below, to capture the help text
            screenshot_element_with_padding(
                page,
                comment_locator,
                "comment_from_file_form.png",
                extra={"y": -30, "height": 230},
            )
            comment_button.click()

            # Take screenshot of group comments with the file comment
            page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
            # Find the comment by text, and locate its parent listitem element
            comment_text = page.get_by_text("File: my-group")
            comment_item = page.get_by_role("listitem").filter(has=comment_text)
            take_screenshot(comment_item, "comment_with_file_link.png")

        # we need a comment on this group before we can submit the review
        # Add private comment
        page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
        comment_button = page.get_by_role("button", name=re.compile(r"^Comment"))
        comment_input = page.locator("#id_comment")
        comment_input.fill("Please confirm if rounding has been applied to these data.")
        if screenshot:
            group_comment_locator = page.locator("#selected-contents").get_by_role(
                "form", name="group-comment-form"
            )
            take_screenshot(group_comment_locator, "group_comment_add.png")
        comment_button.click()

        # return to request homepage
        page.goto(live_server.url + release_request.get_url())

        if screenshot:
            # screenshot the tree after voting
            take_screenshot(page.locator("#tree"), "request_tree_post_voting.png")

        # Submit independent review
        if screenshot:
            take_screenshot(page, "submit_review.png")

        page.locator("#submit-review-button").click()

        if screenshot:
            # move mouse off button to avoid screenshotting tooltips
            move_mouse_from(page)
            take_screenshot(page, "submitted_review.png")

    # Login as output checker and visit pages
    login_as_user(live_server, context, user_dicts["checker1"])
    # Reviews index page
    page.goto(f"{live_server.url}/requests/output_checker")
    take_screenshot(page, "reviews_index.png")
    # Request view
    page.goto(live_server.url + release_request.get_url())
    take_screenshot(page, "request_overview.png")
    # File group
    page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
    take_screenshot(page, "file_group.png")

    # request changes and reset whole group
    page.locator("button[data-modal=group-request-changes]").click()
    take_screenshot(page, "group_request_changes_modal.png")
    page.locator("#group-request-changes-button").click()

    page.locator("button[data-modal=group-reset-votes]").click()
    take_screenshot(page, "group_reset_votes_modal.png")
    page.locator("#group-reset-votes-button").click()

    # Review as each output checker
    do_review()
    login_as_user(live_server, context, user_dicts["checker2"])
    do_review(screenshot=False)

    # take a screenshot of the action required alert
    # reload page to get rid of the "review submitted" success message alert
    page.reload()
    take_screenshot(page, "public_comments_required_before_returning_request.png")

    # Add public comment
    page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
    comment_button = page.get_by_role("button", name=re.compile(r"^Comment"))
    comment_input = page.locator("#id_comment")
    public_visibility_radio = page.locator("input[name=visibility][value=PUBLIC]")
    public_visibility_radio.check()
    comment_input.fill("Is summmary.txt required for output?")
    comment_button.click()
    page.reload()

    # dismiss the action required alert
    content_alert = page.locator("#content").get_by_role("alert")
    content_alert.get_by_role("button").click()
    comments = page.locator("#comments")
    comments.scroll_into_view_if_needed()
    page.mouse.wheel(0, -20)
    screenshot_element_with_padding(page, comments, "reviewed_request_comments.png")

    # Return to researcher
    page.goto(live_server.url + release_request.get_url())
    page.locator("button[data-modal=returnRequest]").click()
    page.locator("#return-request-button").click()

    # Responding to returned request
    login_as_user(live_server, context, user_dicts["author"])

    # Screenshot tree for file review status
    screenshot_element_with_padding(page, page.locator("#tree"), "returned_tree.png")

    # View comments
    page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))

    # dismiss the action required alert
    content_alert.get_by_role("button").click()
    comments.scroll_into_view_if_needed()
    page.mouse.wheel(0, -20)
    screenshot_element_with_padding(page, comments, "returned_request_comments.png")

    page.goto(
        live_server.url
        + release_request.get_url(UrlPath("my-group/outputs/summary.txt"))
    )
    # Change file properties modal
    page.locator("#update-file-modal-button").click()
    form_element = page.get_by_role("form")
    screenshot_element_with_padding(page, form_element, "update_file_properties.png")
    # exit modal
    page.keyboard.press("Escape")
    move_mouse_from(page)

    # take a screenshot of the action required alert
    take_screenshot(page, "comments_required_before_resubmitting_request.png")

    # Withdraw a file after request returned
    page.locator("#withdraw-file-button").click()
    take_screenshot(page, "withdrawn_file.png")

    # Update a file after request returned
    # change the file on disk
    factories.write_workspace_file(
        workspace,
        "outputs/file2.csv",
        contents="Category,Result\nA,1\nB,2\nC,3\nD,4",
    )
    # multiselect view
    page.goto(live_server.url + workspace.get_url(UrlPath("outputs")))
    wait_for_table_load(page)
    take_screenshot(page, "multiselect_update.png")
    # screenshot the tree icon and the page
    take_screenshot(
        page.locator("#tree").get_by_role("link", name="file2.csv"),
        "changed_tree_file.png",
    )
    # file view
    page.goto(live_server.url + workspace.get_url(UrlPath("outputs/file2.csv")))
    wait_for_table_load(page)
    take_screenshot(page, "file_update.png")
    page.locator("button[value=update_files]").click()
    modal_button = page.get_by_role("form").locator("#update-file-button")
    expect(modal_button).to_be_visible()
    take_screenshot(page, "file_update_modal.png")
    # Click the button to update the file in the release request
    modal_button.click()

    # Add comment to group
    page.goto(live_server.url + release_request.get_url(UrlPath("my-group")))
    comment_button = page.get_by_role("button", name=re.compile(r"^Comment"))
    comment_input = page.locator("#id_comment")
    comment_input.fill("File 2 has been updated")
    comment_button.click()
    comments = page.locator("#comments")

    # resubmit
    page.goto(live_server.url + release_request.get_url())
    page.locator("#resubmit-for-review-button").click()

    # checker 1 and 2 review, approve and release
    def do_review_and_approve(username):
        login_as_user(live_server, context, user_dicts[username])
        # file1.csv is already approved, summary.txt has been withdrawn.
        # Approve file2.csv
        page.goto(
            live_server.url
            + release_request.get_url(UrlPath("my-group/outputs/file2.csv"))
        )
        page.locator("#file-approve-button").click()
        # Submit independent review
        page.goto(live_server.url + release_request.get_url())
        page.locator("#submit-review-button").click()

    for username in ["checker1", "checker2"]:
        do_review_and_approve(username)

    # release
    # Mock the responses from job-server
    release_request = factories.refresh_release_request(release_request)
    upload_files_stubber(release_request)
    page.goto(live_server.url + release_request.get_url())

    # Move the mouse off the button so we don't screenshot the tooltip
    move_mouse_from(page)
    take_screenshot(page, "ready_to_release.png")

    # Approve for release
    page.locator("#release-files-button").click()

    expect(page.locator("body")).to_contain_text(
        "Files have been released and will be uploaded to jobs.opensafely.org"
    )
    # Move the mouse off the button so we don't screenshot the tooltip
    move_mouse_from(page)

    file_count_locator = page.locator("#uploaded-files-count")

    # screenshot this page with the spinner
    expect(file_count_locator).to_contain_text("0")
    expect(file_count_locator.locator(".animate-spin")).to_be_visible()

    take_screenshot(page, "request_approved_upload_in_progress.png")

    # upload by running the file uploader for one iteration
    call_command("run_file_uploader", run_fn=Mock(side_effect=[True, False]))

    # wait for the upload count to update. All files are now uploaded
    output_file_count = len(release_request.output_files())
    expect(page.locator("#uploaded-files-count")).to_contain_text(
        str(output_file_count)
    )

    # Make sure the htmx polling has refreshed the page now it's released
    expect(page.get_by_role("heading").get_by_text("Request for")).to_contain_text(
        "RELEASED"
    )
    take_screenshot(page, "request_released.png")


def test_screenshot_comments(page, context, live_server):
    author, user_dicts = get_user_data()

    release_request = factories.create_request_at_status(
        "my-workspace",
        author=author,
        status=RequestStatus.RETURNED,
        files=[factories.request_file(approved=True)],
    )
    # Log in as author
    login_as_user(live_server, context, user_dicts["author"])

    # Go to group
    page.goto(live_server.url + release_request.get_url(UrlPath("group")))

    # Locators for comment elements
    comment_button = page.get_by_role("button", name=re.compile(r"^Comment"))
    comment_input = page.locator("#id_comment")
    add_comment_element = page.locator('label:has-text("Add Comment")').locator("..")

    # Add markdown comments
    def add_comment(comment_text, filename):
        # Fill the comment input element with the markdown text
        comment_input.fill(comment_text)
        # Screenshot before submitting
        take_screenshot(add_comment_element, f"{filename}_1.png")
        comment_button.click()

        # get the parent li element for the last submitted comment
        # Comments are displayed in reverse chronological order, so the last submitted comment is
        # the first visible comment
        # we can't just use the comment_text, because it will be different in the rendered comment
        all_comments = page.locator("li.group.comment_public")
        last_comment = all_comments.nth(0)
        last_comment.scroll_into_view_if_needed()
        # The rendered comment is a bit wide for displaying side by side with the pre-submitted
        # version, so crop it to 50% of its actual width
        screenshot_element_with_padding(
            page,
            last_comment,
            f"{filename}_2.png",
            extra={"y": 10},
            crop={"width": 0.5},
        )

    add_comment("This is **a bold comment**", "markdown_comment_bold")
    add_comment("Example quote:\n>This is airlock!", "markdown_comment_blockquote")
    add_comment(
        "This is an [example link](https://www.example.com/my%20great%20page)",
        "markdown_comment_anchor",
    )
    add_comment("`code example`", "markdown_comment_code")
    add_comment("This is _italicised_ or _emphasised_ text", "markdown_comment_italics")
    add_comment(
        "1. first text\n1. second text\n1. third text\n8. fourth text",
        "markdown_comment_ordered_list",
    )
    add_comment(
        "- First item\n- Second item\n- Third item\n- Fourth item",
        "markdown_comment_unordered_list",
    )


def test_screenshot_withdraw_request(page, context, live_server):
    author, user_dicts = get_user_data()

    release_request = factories.create_request_at_status(
        "my-workspace",
        author=author,
        status=RequestStatus.RETURNED,
        files=[factories.request_file(changes_requested=True)],
    )

    # Log in as author
    login_as_user(live_server, context, user_dicts["author"])

    # View submitted request
    page.goto(live_server.url + release_request.get_url())
    take_screenshot(page, "withdraw_request.png")

    page.locator("[data-modal=withdrawRequest]").click()
    take_screenshot(page, "withdraw_request_modal.png")

    page.locator("#withdraw-request-confirm").click()


def test_screenshot_request_partially_reviewed_icons(page, context, live_server):
    author, user_dicts = get_user_data()
    checker1 = factories.create_airlock_user(
        username="checker1",
        workspaces=[],
        output_checker=True,
    )
    workspace = factories.create_workspace("my-workspace")
    release_request = factories.create_request_at_status(
        workspace,
        author=author,
        status=RequestStatus.SUBMITTED,
        files=[
            factories.request_file(
                path="approved.txt",
                contents="approved",
                approved=True,
                checkers=[checker1],
            ),
            factories.request_file(
                path="changes_requested.txt",
                contents="changes",
                changes_requested=True,
                checkers=[checker1],
            ),
            factories.request_file(path="pending_review.txt", contents="pending"),
            factories.request_file(
                path="withdrawn.txt",
                contents="withdrawn",
                filetype=RequestFileType.WITHDRAWN,
            ),
            factories.request_file(
                path="supporting.txt",
                contents="supporting",
                filetype=RequestFileType.SUPPORTING,
            ),
        ],
    )

    login_as_user(live_server, context, user_dicts["checker1"])

    # View request
    page.goto(live_server.url + release_request.get_url())

    # screenshot the tree
    take_screenshot(page.locator("#tree"), "request_independent_review_file_icons.png")

    login_as_user(live_server, context, user_dicts["author"])

    # View request
    page.goto(live_server.url + release_request.get_url())

    # screenshot the tree
    take_screenshot(
        page.locator("#tree"), "request_independent_review_researcher_file_icons.png"
    )


def test_screenshot_request_reviewed_icons(page, context, live_server):
    author, user_dicts = get_user_data()
    checker1 = factories.create_airlock_user(
        username="checker1",
        workspaces=[],
        output_checker=True,
    )
    checker2 = factories.create_airlock_user(
        username="checker2",
        workspaces=[],
        output_checker=True,
    )
    workspace = factories.create_workspace("my-workspace")
    release_request = factories.create_request_at_status(
        workspace,
        author=author,
        status=RequestStatus.REVIEWED,
        files=[
            factories.request_file(
                path="approved.txt",
                contents="approved",
                approved=True,
                checkers=[checker1, checker2],
            ),
            factories.request_file(
                path="changes_requested.txt",
                contents="changes",
                changes_requested=True,
                checkers=[checker1, checker2],
            ),
            factories.request_file(
                path="conflicted.txt",
                contents="conflicted",
                approved=True,
                checkers=[checker1, checker2],
            ),
            factories.request_file(
                path="withdrawn.txt",
                contents="withdrawn",
                filetype=RequestFileType.WITHDRAWN,
            ),
            factories.request_file(
                path="supporting.txt",
                contents="supporting",
                filetype=RequestFileType.SUPPORTING,
            ),
        ],
    )
    # change one of the votes to changes requested on the conflicted file
    conflicted_file = release_request.get_request_file_from_output_path(
        "conflicted.txt"
    )
    bll.request_changes_to_file(release_request, conflicted_file, checker1)

    login_as_user(live_server, context, user_dicts["checker1"])

    # View request
    page.goto(live_server.url + release_request.get_url())

    # screenshot the tree
    take_screenshot(page.locator("#tree"), "request_reviewed_file_icons.png")


def test_screenshot_workspace_icons(page, context, live_server, mock_old_api):
    author, user_dicts = get_user_data()
    checker1 = factories.create_airlock_user(
        username="checker1",
        workspaces=[],
        output_checker=True,
    )
    checker2 = factories.create_airlock_user(
        username="checker2",
        workspaces=[],
        output_checker=True,
    )
    workspace = factories.create_workspace("my-workspace")
    factories.write_workspace_file(
        workspace, path="not_added_to_request.txt", contents="not added"
    )
    factories.write_workspace_file(
        workspace, path="already_released.txt", contents="released"
    )
    factories.create_request_at_status(
        workspace,
        author=author,
        status=RequestStatus.RELEASED,
        files=[
            factories.request_file(
                path="already_released.txt", contents="released", approved=True
            )
        ],
    )
    factories.create_request_at_status(
        workspace,
        author=author,
        status=RequestStatus.SUBMITTED,
        files=[
            factories.request_file(path="added_to_request.txt", contents="approved"),
            factories.request_file(
                path="updated.txt",
                contents="updated",
                changes_requested=True,
                checkers=[checker1, checker2],
            ),
        ],
    )

    # update the contents of updated.txt on disk
    factories.write_workspace_file(
        workspace,
        "updated.txt",
        contents="new content",
    )

    login_as_user(live_server, context, user_dicts["author"])
    # View workspace
    page.goto(live_server.url + workspace.get_url())

    # screenshot the tree
    take_screenshot(page.locator("#tree"), "workspace_file_icons.png")


def test_screenshot_copiloted_workspace(page, live_server, context):
    _, user_dicts = get_user_data()

    # set up a workspace with files in a subdirectory
    workspace = factories.create_workspace("workspace-1")

    factories.write_workspace_file(
        workspace,
        "outputs/file1.csv",
        "Age Band,Mean\n0-20,10\n21-40,20\n41-60,30\n60+,40",
    )
    factories.write_workspace_file(
        workspace,
        "outputs/file2.csv",
        "Variable 1,Variable 2\nA,1\nB,2\nC,3\nD,4",
    )

    # Log in as a copilot
    login_as_user(live_server, context, user_dicts["copilot"])
    page.goto(live_server.url + "/copiloted-workspaces")

    # workspaces index page
    take_screenshot(page, "copiloted_workspaces_index.png")

    # workspace file view
    page.goto(live_server.url + workspace.get_url(UrlPath("outputs/file1.csv")))
    page.locator("#add-file-modal-button").hover()
    expect(page.get_by_text("You do not have permission to add files")).to_be_visible()
    take_screenshot(
        page.locator("#selected-contents"), "copiloted_workspace_file_add.png"
    )


def test_screenshot_out_of_date_action_toggle(page, live_server, context):
    workspace = factories.create_workspace("my-workspace")
    factories.write_workspace_file(workspace, "outputs/file.csv", "col\n1\n2")
    factories.write_workspace_file(workspace, "outputs/stale.txt", "old output")
    workspace = factories.refresh_workspace("my-workspace")
    workspace.manifest["outputs"]["outputs/stale.txt"]["out_of_date_action"] = True
    workspace.manifest_path().write_text(json.dumps(workspace.manifest))

    login_as_user(
        live_server,
        context,
        user_dict={
            "username": "author",
            "workspaces": {
                "my-workspace": {
                    "project_details": {"name": "My Project", "ongoing": True},
                    "archived": False,
                },
            },
        },
    )
    # increase the viewport so both hidden and shown toggle text is displayed on one
    # line, for nicer screenshots.
    page.set_viewport_size({"width": 1600, "height": 900})
    page.goto(live_server.url + "/workspaces/view/my-workspace/outputs/file.csv")
    wait_for_table_load(page)

    # Verify page loaded correctly and toolbar is present
    expect(page.locator("#tree-container")).to_be_visible()
    expect(page.locator("#tree-container")).to_contain_text("out-of-date", timeout=5000)

    # Default state: notice strip shows count, stale file hidden
    screenshot_element_with_padding(
        page,
        page.locator("#tree-container .border-b"),
        "workspace_out_of_date_hidden.png",
    )

    # Reveal out-of-date outputs
    click_and_htmx(page, page.locator("#tree-container button[hx-post]"))

    # Toggle strip now shows "shown" state
    screenshot_element_with_padding(
        page,
        page.locator("#tree-container .border-b"),
        "workspace_out_of_date_shown.png",
    )
