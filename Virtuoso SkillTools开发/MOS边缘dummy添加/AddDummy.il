; AddDummy.il
; Copy the leftmost and rightmost selected PCell instances as edge dummies.
; The horizontal edge-to-edge spacing is fixed at 0 um.

procedure(AddDummy()
  let((cv selected valid firstInst refLib refCell refView
       leftInst rightInst leftX rightX bbox
       leftWidth rightWidth gap leftDx rightDx
       leftDummy rightDummy obj)

    gap = 0.0
    cv = geGetEditCellView()
    selected = geGetSelSet()

    if(cv then
      if(cv~>viewName == "layout" then
        if(length(selected) > 0 then
          valid = t

          foreach(obj selected
            unless(obj~>objType == "inst"
              valid = nil
            )
          )

          if(valid then
            firstInst = car(selected)
            refLib = firstInst~>master~>libName
            refCell = firstInst~>master~>cellName
            refView = firstInst~>master~>viewName

            foreach(obj selected
              unless(equal(obj~>master~>libName refLib) &&
                     equal(obj~>master~>cellName refCell) &&
                     equal(obj~>master~>viewName refView)
                valid = nil
              )
            )

            if(valid then
              leftInst = firstInst
              rightInst = firstInst
              leftX = caar(firstInst~>bBox)
              rightX = caadr(firstInst~>bBox)

              foreach(obj selected
                bbox = obj~>bBox

                when(caar(bbox) < leftX
                  leftX = caar(bbox)
                  leftInst = obj
                )

                when(caadr(bbox) > rightX
                  rightX = caadr(bbox)
                  rightInst = obj
                )
              )

              leftWidth = caadr(leftInst~>bBox) - caar(leftInst~>bBox)
              rightWidth = caadr(rightInst~>bBox) - caar(rightInst~>bBox)
              leftDx = -(leftWidth + gap)
              rightDx = rightWidth + gap

              leftDummy = dbCopyFig(
                leftInst
                cv
                list(list(leftDx 0.0) "R0" 1.0)
              )

              rightDummy = dbCopyFig(
                rightInst
                cv
                list(list(rightDx 0.0) "R0" 1.0)
              )

              if(leftDummy && rightDummy then
                printf("\n========================================\n")
                printf(" Add Dummy v0.2\n")
                printf("========================================\n")
                printf("Cell             : %s/%s\n" refLib refCell)
                printf("Selected         : %d\n" length(selected))
                printf("Edge spacing     : %.3f um\n" gap)
                printf("Left source      : %L\n" leftInst~>name)
                printf("Right source     : %L\n" rightInst~>name)
                printf("Left dummy bBox  : %L\n" leftDummy~>bBox)
                printf("Right dummy bBox : %L\n" rightDummy~>bBox)
                printf("Created dummies  : 2\n")
                printf("RESULT            : SUCCESS\n\n")
                t
              else
                printf("\nERROR: One or both PCell copies failed.\n")
                nil
              )
            else
              printf("\nERROR: Select instances from one Library/Cell/View only.\n")
              nil
            )
          else
            printf("\nERROR: Select PCell instances only. Shapes and labels are not supported.\n")
            nil
          )
        else
          printf("\nERROR: No instances selected.\n")
          nil
        )
      else
        printf("\nERROR: The active cellView is not a layout.\n")
        nil
      )
    else
      printf("\nERROR: No active editable cellView.\n")
      nil
    )
  )
)

printf("\nAddDummy.il loaded. Select one device row and run AddDummy().\n")
