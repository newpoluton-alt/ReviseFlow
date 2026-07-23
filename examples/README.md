# Demo dataset

`customer-accounts.csv` is a deliberately small, human-readable fixture for the
review workflow. It contains representative quality problems without containing
real customer data:

- leading and trailing whitespace;
- uppercase email addresses;
- an impossible calendar date;
- numeric values containing grouping separators or padding;
- boolean values encoded in multiple ways;
- a missing required-looking value;
- an extreme spend outlier;
- inconsistent country and plan labels.

Upload it from the ReviseFlow workspace to see proposed changes, group review,
audit events, rollback, and export without preparing your own file.
